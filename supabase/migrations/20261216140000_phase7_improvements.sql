-- Phase 7 improvements: hybrid retrieval RPC and least-privilege worker/dispatcher roles.

create or replace function public.match_document_chunks_hybrid(
  p_workspace_id uuid,
  p_query_embedding text,
  p_query_text text,
  p_document_ids uuid[] default null,
  p_top_k integer default 8,
  p_min_similarity double precision default 0.0,
  p_lexical_weight double precision default 0.15
)
returns table (
  chunk_id uuid,
  workspace_id uuid,
  document_id uuid,
  version_id uuid,
  version integer,
  document_title text,
  chunk_index integer,
  page_start integer,
  page_end integer,
  text text,
  similarity double precision,
  lexical_score double precision
)
language plpgsql
stable
security definer
set search_path = public, extensions, private, pg_temp
as $$
declare
  query_vector extensions.vector(384);
  limit_count integer := greatest(least(coalesce(p_top_k, 8), 20), 1);
  lexical_weight double precision := greatest(least(coalesce(p_lexical_weight, 0.15), 1.0), 0.0);
  query_text text := btrim(coalesce(p_query_text, ''));
begin
  if auth.uid() is null or not private.is_workspace_member(p_workspace_id) then
    return;
  end if;
  if p_query_embedding is null or p_query_embedding = '' then
    return;
  end if;
  begin
    query_vector := p_query_embedding::extensions.vector(384);
  exception
    when others then
      return;
  end;

  if p_document_ids is not null and cardinality(p_document_ids) > 0 then
    if exists (
      select 1
      from unnest(p_document_ids) as requested(document_id)
      where not exists (
        select 1 from public.documents d2
        where d2.id = requested.document_id and d2.workspace_id = p_workspace_id
      )
    ) then
      return;
    end if;
  end if;

  return query
  with candidates as (
    select
      c.id as chunk_id,
      c.workspace_id,
      c.document_id,
      c.version_id,
      dv.version,
      d.title as document_title,
      c.chunk_index,
      c.page_start,
      c.page_end,
      c.text,
      (1 - (c.embedding <=> query_vector))::double precision as vector_sim,
      case
        when query_text = '' then 0::double precision
        else ts_rank_cd(
          to_tsvector('simple', c.text),
          websearch_to_tsquery('simple', query_text)
        )::double precision
      end as lex
    from public.document_chunks c
    join public.documents d
      on d.workspace_id = c.workspace_id and d.id = c.document_id
    join public.document_versions dv
      on dv.id = c.version_id
     and dv.workspace_id = c.workspace_id
     and dv.document_id = c.document_id
    where c.workspace_id = p_workspace_id
      and d.status = 'ready'
      and d.active_version is not null
      and dv.version = d.active_version
      and c.embedding is not null
      and (
        p_document_ids is null
        or cardinality(p_document_ids) = 0
        or c.document_id = any(p_document_ids)
      )
      and (1 - (c.embedding <=> query_vector)) >= coalesce(p_min_similarity, 0.0)
  )
  select
    chunk_id,
    workspace_id,
    document_id,
    version_id,
    version,
    document_title,
    chunk_index,
    page_start,
    page_end,
    text,
    (vector_sim + lexical_weight * least(lex, 1.0))::double precision as similarity,
    lex as lexical_score
  from candidates
  order by (vector_sim + lexical_weight * least(lex, 1.0)) desc, vector_sim desc
  limit limit_count;
end;
$$;

revoke all on function public.match_document_chunks_hybrid(uuid, text, text, uuid[], integer, double precision, double precision) from public, anon;
grant execute on function public.match_document_chunks_hybrid(uuid, text, text, uuid[], integer, double precision, double precision) to authenticated;

-- Least-privilege worker/dispatcher roles (NOLOGIN locally; SET ROLE after connect).
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'documind_worker') then
    create role documind_worker nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'documind_dispatcher') then
    create role documind_dispatcher nologin;
  end if;
end $$;

grant usage on schema private to documind_worker, documind_dispatcher;
revoke all on all tables in schema public from documind_worker, documind_dispatcher;
revoke all on all tables in schema private from documind_worker, documind_dispatcher;

grant execute on function private.claim_ingestion_job(uuid, text, integer) to documind_worker;
grant execute on function private.update_ingestion_progress(uuid, text, text, jsonb, integer) to documind_worker;
grant execute on function private.fail_ingestion_job(uuid, text, text, boolean, integer) to documind_worker;
grant execute on function private.complete_ingestion_job(uuid, text, jsonb, text, text, text, integer, jsonb) to documind_worker;

create or replace function private.claim_outbox_events(
  p_batch integer default 20,
  p_lease_seconds integer default 30,
  p_max_attempts integer default 10
)
returns table (event_id uuid, job_id uuid, attempts integer)
language sql
security definer
set search_path = private, pg_temp
as $$
  with due as (
    select id
    from private.outbox_events
    where publish_status in ('pending', 'failed')
      and available_at <= now()
      and (lease_expires_at is null or lease_expires_at < now())
      and attempts < greatest(coalesce(p_max_attempts, 10), 1)
    order by available_at asc
    limit greatest(least(coalesce(p_batch, 20), 200), 1)
    for update skip locked
  )
  update private.outbox_events e
  set attempts = e.attempts + 1,
      lease_expires_at = now() + make_interval(secs => greatest(coalesce(p_lease_seconds, 30), 1))
  from due
  where e.id = due.id
  returning e.id as event_id, e.job_id, e.attempts;
$$;

create or replace function private.mark_outbox_published(p_event_id uuid)
returns void
language sql
security definer
set search_path = private, pg_temp
as $$
  update private.outbox_events
  set publish_status = 'published',
      published_at = now(),
      lease_expires_at = null,
      last_error_code = null
  where id = p_event_id;
$$;

create or replace function private.mark_outbox_failed(p_event_id uuid, p_backoff_seconds integer)
returns void
language sql
security definer
set search_path = private, pg_temp
as $$
  update private.outbox_events
  set publish_status = 'failed',
      lease_expires_at = null,
      last_error_code = 'broker_publish_failed',
      available_at = now() + make_interval(secs => greatest(coalesce(p_backoff_seconds, 1), 0))
  where id = p_event_id;
$$;

revoke all on function private.claim_outbox_events(integer, integer, integer) from public, anon, authenticated;
revoke all on function private.mark_outbox_published(uuid) from public, anon, authenticated;
revoke all on function private.mark_outbox_failed(uuid, integer) from public, anon, authenticated;
grant execute on function private.claim_outbox_events(integer, integer, integer) to documind_dispatcher;
grant execute on function private.mark_outbox_published(uuid) to documind_dispatcher;
grant execute on function private.mark_outbox_failed(uuid, integer) to documind_dispatcher;
grant execute on function private.reconcile_stale_leases(integer) to documind_dispatcher;
