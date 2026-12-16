-- Phase 2: ingestion job lifecycle, retry, deletion and safe job status access.

alter table public.documents
  add column safe_error_code text
    check (safe_error_code is null or char_length(safe_error_code) <= 64);

alter table private.ingestion_jobs
  add column stage text not null default 'validating'
    check (stage in ('validating', 'extracting', 'embedding', 'indexing')),
  add column progress jsonb not null default '{}'::jsonb;

alter table private.outbox_events
  drop constraint outbox_events_publish_status_check;

alter table private.outbox_events
  add constraint outbox_events_publish_status_check
  check (publish_status in ('pending', 'published', 'failed', 'cancelled'));

-- ---------------------------------------------------------------------------
-- User-facing RPCs (called with caller JWT, membership checked inside)
-- ---------------------------------------------------------------------------

create or replace function public.enqueue_ingestion(
  p_document_id uuid,
  p_version_id uuid,
  p_idempotency_key text
)
returns jsonb
language plpgsql
security definer
set search_path = public, private, pg_temp
as $$
declare
  caller uuid := auth.uid();
  doc public.documents%rowtype;
  ver public.document_versions%rowtype;
  existing_job uuid;
  new_job uuid;
begin
  if caller is null then
    return jsonb_build_object('ok', false, 'error', 'unauthorized');
  end if;
  if p_idempotency_key is null or char_length(p_idempotency_key) not between 1 and 200 then
    return jsonb_build_object('ok', false, 'error', 'invalid_idempotency_key');
  end if;

  select * into doc
  from public.documents
  where id = p_document_id
  for update;

  if not found then
    return jsonb_build_object('ok', false, 'error', 'not_found');
  end if;
  if not private.has_workspace_role(doc.workspace_id, array['owner', 'member']) then
    return jsonb_build_object('ok', false, 'error', 'not_found');
  end if;
  if doc.status = 'deleting' then
    return jsonb_build_object('ok', false, 'error', 'deleting');
  end if;

  select * into ver
  from public.document_versions
  where id = p_version_id
    and document_id = doc.id
    and workspace_id = doc.workspace_id;

  if not found then
    return jsonb_build_object('ok', false, 'error', 'not_found');
  end if;

  select id into existing_job
  from private.ingestion_jobs
  where document_id = doc.id
    and version_id = ver.id
    and idempotency_key = p_idempotency_key;

  if existing_job is not null then
    return jsonb_build_object('ok', true, 'job_id', existing_job::text, 'document_id', doc.id::text);
  end if;

  update public.documents
  set status = 'queued', safe_error_code = null, updated_at = now()
  where id = doc.id;

  insert into private.ingestion_jobs (workspace_id, document_id, version_id, idempotency_key)
  values (doc.workspace_id, doc.id, ver.id, p_idempotency_key)
  returning id into new_job;

  insert into private.outbox_events (job_id, event_type)
  values (new_job, 'ingestion.requested');

  return jsonb_build_object('ok', true, 'job_id', new_job::text, 'document_id', doc.id::text);
end;
$$;

create or replace function public.retry_document_ingestion(p_document_id uuid)
returns jsonb
language plpgsql
security definer
set search_path = public, private, pg_temp
as $$
declare
  caller uuid := auth.uid();
  doc public.documents%rowtype;
  latest_version uuid;
  new_job uuid;
begin
  if caller is null then
    return jsonb_build_object('ok', false, 'error', 'unauthorized');
  end if;

  select * into doc
  from public.documents
  where id = p_document_id
  for update;

  if not found then
    return jsonb_build_object('ok', false, 'error', 'not_found');
  end if;
  if not private.has_workspace_role(doc.workspace_id, array['owner', 'member']) then
    return jsonb_build_object('ok', false, 'error', 'not_found');
  end if;
  if doc.status = 'deleting' then
    return jsonb_build_object('ok', false, 'error', 'deleting');
  end if;
  if doc.status <> 'failed' then
    return jsonb_build_object('ok', false, 'error', 'not_failed');
  end if;

  select id into latest_version
  from public.document_versions
  where document_id = doc.id
  order by version desc
  limit 1;

  if latest_version is null then
    return jsonb_build_object('ok', false, 'error', 'no_version');
  end if;

  update public.documents
  set status = 'queued', safe_error_code = null, updated_at = now()
  where id = doc.id;

  insert into private.ingestion_jobs (workspace_id, document_id, version_id, idempotency_key)
  values (doc.workspace_id, doc.id, latest_version, 'retry-' || gen_random_uuid()::text)
  returning id into new_job;

  insert into private.outbox_events (job_id, event_type)
  values (new_job, 'ingestion.retry');

  return jsonb_build_object(
    'ok', true,
    'job_id', new_job::text,
    'document_id', doc.id::text,
    'workspace_id', doc.workspace_id::text
  );
end;
$$;

create or replace function public.begin_document_deletion(p_document_id uuid)
returns jsonb
language plpgsql
security definer
set search_path = public, private, pg_temp
as $$
declare
  caller uuid := auth.uid();
  doc public.documents%rowtype;
begin
  if caller is null then
    return jsonb_build_object('ok', false, 'error', 'unauthorized');
  end if;

  select * into doc
  from public.documents
  where id = p_document_id
  for update;

  if not found then
    return jsonb_build_object('ok', false, 'error', 'not_found');
  end if;
  if not private.is_workspace_member(doc.workspace_id) then
    return jsonb_build_object('ok', false, 'error', 'not_found');
  end if;
  if not private.has_workspace_role(doc.workspace_id, array['owner', 'member']) then
    return jsonb_build_object('ok', false, 'error', 'forbidden');
  end if;

  if doc.status <> 'deleting' then
    update public.documents
    set status = 'deleting', updated_at = now()
    where id = doc.id;
  end if;

  update private.ingestion_jobs
  set state = 'cancelled',
      lease_owner = null,
      lease_expires_at = null,
      updated_at = now()
  where document_id = doc.id
    and state in ('pending', 'running');

  update private.outbox_events e
  set publish_status = 'cancelled',
      last_error_code = 'document_deleting'
  from private.ingestion_jobs j
  where e.job_id = j.id
    and j.document_id = doc.id
    and e.publish_status in ('pending', 'failed');

  return jsonb_build_object(
    'ok', true,
    'storage_key', doc.storage_key,
    'workspace_id', doc.workspace_id::text,
    'status', 'deleting'
  );
end;
$$;

create or replace function private.job_status_json(j private.ingestion_jobs)
returns jsonb
language sql
stable
set search_path = public, private, pg_temp
as $$
  select jsonb_build_object(
    'id', j.id,
    'workspace_id', j.workspace_id,
    'document_id', j.document_id,
    'version_id', j.version_id,
    'state', j.state,
    'attempts', j.attempts,
    'max_attempts', j.max_attempts,
    'stage', j.stage,
    'progress', j.progress,
    'safe_error_code', j.safe_error_code,
    'created_at', j.created_at,
    'updated_at', j.updated_at
  );
$$;

create or replace function public.get_ingestion_job(p_job_id uuid)
returns jsonb
language plpgsql
stable
security definer
set search_path = public, private, pg_temp
as $$
declare
  j private.ingestion_jobs%rowtype;
begin
  select * into j from private.ingestion_jobs where id = p_job_id;
  if not found or not private.is_workspace_member(j.workspace_id) then
    return null;
  end if;
  return private.job_status_json(j);
end;
$$;

create or replace function public.get_latest_document_job(p_document_id uuid)
returns jsonb
language plpgsql
stable
security definer
set search_path = public, private, pg_temp
as $$
declare
  doc public.documents%rowtype;
  j private.ingestion_jobs%rowtype;
begin
  select * into doc from public.documents where id = p_document_id;
  if not found or not private.is_workspace_member(doc.workspace_id) then
    return null;
  end if;

  select * into j
  from private.ingestion_jobs
  where document_id = doc.id
  order by created_at desc
  limit 1;

  if not found then
    return null;
  end if;
  return private.job_status_json(j);
end;
$$;

revoke all on function public.enqueue_ingestion(uuid, uuid, text) from public, anon;
revoke all on function public.retry_document_ingestion(uuid) from public, anon;
revoke all on function public.begin_document_deletion(uuid) from public, anon;
revoke all on function public.get_ingestion_job(uuid) from public, anon;
revoke all on function public.get_latest_document_job(uuid) from public, anon;
revoke all on function private.job_status_json(private.ingestion_jobs) from public, anon;
grant execute on function public.enqueue_ingestion(uuid, uuid, text) to authenticated;
grant execute on function public.retry_document_ingestion(uuid) to authenticated;
grant execute on function public.begin_document_deletion(uuid) to authenticated;
grant execute on function public.get_ingestion_job(uuid) to authenticated;
grant execute on function public.get_latest_document_job(uuid) to authenticated;

-- ---------------------------------------------------------------------------
-- Worker/dispatcher RPCs (private schema, invoked with server-only connection)
-- ---------------------------------------------------------------------------

create or replace function private.claim_ingestion_job(
  p_job_id uuid,
  p_lease_owner text,
  p_lease_seconds integer
)
returns jsonb
language plpgsql
security definer
set search_path = public, private, pg_temp
as $$
declare
  j private.ingestion_jobs%rowtype;
  doc public.documents%rowtype;
  ver public.document_versions%rowtype;
begin
  select * into j from private.ingestion_jobs where id = p_job_id for update;
  if not found then
    return jsonb_build_object('status', 'not_found');
  end if;

  select * into doc
  from public.documents
  where id = j.document_id and workspace_id = j.workspace_id
  for update;
  if not found then
    return jsonb_build_object('status', 'document_missing');
  end if;

  if doc.status = 'deleting' then
    update private.ingestion_jobs
    set state = 'cancelled', lease_owner = null, lease_expires_at = null, updated_at = now()
    where id = j.id;
    return jsonb_build_object('status', 'deleting');
  end if;

  if j.state not in ('pending', 'running') then
    return jsonb_build_object('status', 'terminal');
  end if;

  if j.state = 'running' and j.lease_expires_at is not null and j.lease_expires_at > now() then
    return jsonb_build_object('status', 'leased');
  end if;

  if j.attempts >= j.max_attempts then
    update private.ingestion_jobs
    set state = 'failed',
        safe_error_code = 'max_attempts_exceeded',
        lease_owner = null,
        lease_expires_at = null,
        updated_at = now()
    where id = j.id;
    update public.documents
    set status = 'failed', safe_error_code = 'max_attempts_exceeded', updated_at = now()
    where id = doc.id;
    return jsonb_build_object('status', 'max_attempts');
  end if;

  update private.ingestion_jobs
  set state = 'running',
      attempts = attempts + 1,
      lease_owner = p_lease_owner,
      lease_expires_at = now() + make_interval(secs => greatest(p_lease_seconds, 1)),
      heartbeat_at = now(),
      stage = 'validating',
      progress = '{}'::jsonb,
      safe_error_code = null,
      updated_at = now()
  where id = j.id
  returning * into j;

  update public.documents
  set status = 'processing', safe_error_code = null, updated_at = now()
  where id = doc.id;

  select * into ver from public.document_versions where id = j.version_id;

  return jsonb_build_object(
    'status', 'claimed',
    'job_id', j.id,
    'workspace_id', j.workspace_id,
    'document_id', j.document_id,
    'version_id', j.version_id,
    'attempts', j.attempts,
    'max_attempts', j.max_attempts,
    'version', ver.version,
    'storage_key', doc.storage_key,
    'mime_type', doc.mime_type,
    'title', doc.title,
    'size_bytes', doc.size_bytes
  );
end;
$$;

create or replace function private.update_ingestion_progress(
  p_job_id uuid,
  p_lease_owner text,
  p_stage text,
  p_progress jsonb,
  p_lease_seconds integer
)
returns boolean
language plpgsql
security definer
set search_path = public, private, pg_temp
as $$
begin
  if p_stage not in ('validating', 'extracting', 'embedding', 'indexing') then
    return false;
  end if;
  update private.ingestion_jobs j
  set stage = p_stage,
      progress = coalesce(p_progress, '{}'::jsonb),
      heartbeat_at = now(),
      lease_expires_at = now() + make_interval(secs => greatest(p_lease_seconds, 1)),
      updated_at = now()
  where j.id = p_job_id
    and j.state = 'running'
    and j.lease_owner = p_lease_owner
    and exists (
      select 1 from public.documents d
      where d.id = j.document_id and d.status <> 'deleting'
    );
  return found;
end;
$$;

create or replace function private.fail_ingestion_job(
  p_job_id uuid,
  p_lease_owner text,
  p_error_code text,
  p_retryable boolean,
  p_delay_seconds integer default 0
)
returns text
language plpgsql
security definer
set search_path = public, private, pg_temp
as $$
declare
  j private.ingestion_jobs%rowtype;
  doc public.documents%rowtype;
  safe_code text := left(coalesce(nullif(btrim(p_error_code), ''), 'ingestion_failed'), 64);
begin
  select * into j from private.ingestion_jobs where id = p_job_id for update;
  if not found or j.state <> 'running' or j.lease_owner is distinct from p_lease_owner then
    return 'ignored';
  end if;

  select * into doc
  from public.documents
  where id = j.document_id and workspace_id = j.workspace_id
  for update;
  if not found then
    return 'ignored';
  end if;

  if doc.status = 'deleting' then
    update private.ingestion_jobs
    set state = 'cancelled', lease_owner = null, lease_expires_at = null, updated_at = now()
    where id = j.id;
    return 'ignored';
  end if;

  if p_retryable and j.attempts < j.max_attempts then
    update private.ingestion_jobs
    set state = 'pending',
        lease_owner = null,
        lease_expires_at = null,
        safe_error_code = safe_code,
        updated_at = now()
    where id = j.id;
    update public.documents
    set status = 'queued', safe_error_code = safe_code, updated_at = now()
    where id = doc.id;
    insert into private.outbox_events (job_id, event_type, available_at)
    values (j.id, 'ingestion.retry', now() + make_interval(secs => greatest(p_delay_seconds, 0)));
    return 'retry';
  end if;

  update private.ingestion_jobs
  set state = 'failed',
      lease_owner = null,
      lease_expires_at = null,
      safe_error_code = safe_code,
      updated_at = now()
  where id = j.id;
  update public.documents
  set status = 'failed', safe_error_code = safe_code, updated_at = now()
  where id = doc.id;
  return 'failed';
end;
$$;

create or replace function private.complete_ingestion_job(
  p_job_id uuid,
  p_lease_owner text,
  p_extraction_metadata jsonb,
  p_embedding_provider text,
  p_embedding_model text,
  p_embedding_revision text,
  p_embedding_dimension integer,
  p_chunks jsonb
)
returns text
language plpgsql
security definer
set search_path = public, private, pg_temp
as $$
declare
  j private.ingestion_jobs%rowtype;
  doc public.documents%rowtype;
  ver public.document_versions%rowtype;
begin
  select * into j from private.ingestion_jobs where id = p_job_id for update;
  if not found or j.state <> 'running' or j.lease_owner is distinct from p_lease_owner then
    return 'ignored';
  end if;

  select * into doc
  from public.documents
  where id = j.document_id and workspace_id = j.workspace_id
  for update;
  if not found then
    return 'ignored';
  end if;

  if doc.status = 'deleting' then
    update private.ingestion_jobs
    set state = 'cancelled', lease_owner = null, lease_expires_at = null, updated_at = now()
    where id = j.id;
    return 'discarded';
  end if;

  if p_chunks is null or jsonb_array_length(p_chunks) = 0 then
    return 'empty_chunks';
  end if;
  if p_embedding_dimension is distinct from 384 then
    return 'invalid_dimension';
  end if;

  select * into ver from public.document_versions where id = j.version_id;

  delete from public.document_chunks
  where version_id = j.version_id
    and document_id = j.document_id
    and workspace_id = j.workspace_id;

  insert into public.document_chunks (
    workspace_id, document_id, version_id, chunk_index,
    page_start, page_end, text, token_count, embedding, metadata
  )
  select
    j.workspace_id,
    j.document_id,
    j.version_id,
    (c ->> 'chunk_index')::integer,
    nullif(c ->> 'page_start', '')::integer,
    nullif(c ->> 'page_end', '')::integer,
    c ->> 'text',
    (c ->> 'token_count')::integer,
    (c ->> 'embedding')::extensions.vector(384),
    coalesce(c -> 'metadata', '{}'::jsonb)
  from jsonb_array_elements(p_chunks) as c;

  update public.document_versions
  set extraction_metadata = coalesce(p_extraction_metadata, '{}'::jsonb),
      embedding_provider = p_embedding_provider,
      embedding_model = p_embedding_model,
      embedding_revision = p_embedding_revision,
      embedding_dimension = p_embedding_dimension
  where id = j.version_id;

  update public.documents d
  set active_version = ver.version,
      status = 'ready',
      safe_error_code = null,
      updated_at = now()
  where d.id = j.document_id;

  update private.ingestion_jobs
  set state = 'succeeded',
      stage = 'indexing',
      progress = jsonb_build_object('chunks_indexed', jsonb_array_length(p_chunks)),
      lease_owner = null,
      lease_expires_at = null,
      safe_error_code = null,
      updated_at = now()
  where id = j.id;

  return 'completed';
end;
$$;

revoke all on function private.claim_ingestion_job(uuid, text, integer) from public, anon, authenticated;
revoke all on function private.update_ingestion_progress(uuid, text, text, jsonb, integer) from public, anon, authenticated;
revoke all on function private.fail_ingestion_job(uuid, text, text, boolean, integer) from public, anon, authenticated;
revoke all on function private.complete_ingestion_job(uuid, text, jsonb, text, text, text, integer, jsonb) from public, anon, authenticated;

-- Useful indexes for worker/dispatcher queries.
create index if not exists ingestion_jobs_running_lease_idx
  on private.ingestion_jobs (state, lease_expires_at);
