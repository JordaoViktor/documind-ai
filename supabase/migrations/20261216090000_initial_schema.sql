-- DocuMind AI initial schema: workspace isolation, documents, chat, jobs and storage.
-- Single source of truth for local and hosted Supabase environments.

create schema if not exists extensions;
create extension if not exists vector with schema extensions;

create schema if not exists private;
revoke all on schema private from public, anon, authenticated;
grant usage on schema private to postgres, service_role;
grant usage on schema private to authenticated;

-- ---------------------------------------------------------------------------
-- Core user-facing tables (exposed via PostgREST, protected by RLS)
-- ---------------------------------------------------------------------------

create table public.workspaces (
  id uuid primary key default gen_random_uuid(),
  name text not null check (char_length(btrim(name)) between 1 and 120),
  created_by uuid not null references auth.users (id) on delete restrict,
  created_at timestamptz not null default now()
);

create table public.workspace_members (
  workspace_id uuid not null references public.workspaces (id) on delete cascade,
  user_id uuid not null references auth.users (id) on delete cascade,
  role text not null check (role in ('owner', 'member', 'viewer')),
  created_at timestamptz not null default now(),
  primary key (workspace_id, user_id)
);
create index workspace_members_user_id_idx on public.workspace_members (user_id);

create table public.documents (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references public.workspaces (id) on delete cascade,
  uploaded_by uuid not null references auth.users (id) on delete restrict,
  title text not null check (char_length(btrim(title)) between 1 and 255),
  storage_key text not null check (char_length(storage_key) between 1 and 1024),
  mime_type text not null check (char_length(mime_type) between 1 and 255),
  size_bytes bigint not null check (size_bytes > 0),
  sha256 text not null check (sha256 ~ '^[0-9a-f]{64}$'),
  status text not null default 'uploaded'
    check (status in ('uploaded', 'queued', 'processing', 'ready', 'failed', 'deleting')),
  active_version integer check (active_version is null or active_version > 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (workspace_id, id),
  unique (workspace_id, storage_key)
);
create index documents_workspace_created_idx on public.documents (workspace_id, created_at desc);

create table public.document_versions (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  document_id uuid not null,
  version integer not null check (version > 0),
  extraction_metadata jsonb not null default '{}'::jsonb,
  embedding_provider text,
  embedding_model text,
  embedding_revision text,
  embedding_dimension integer check (embedding_dimension is null or embedding_dimension = 384),
  created_at timestamptz not null default now(),
  unique (document_id, version),
  unique (workspace_id, document_id, version),
  unique (id, workspace_id, document_id),
  foreign key (workspace_id, document_id)
    references public.documents (workspace_id, id) on delete cascade
);

alter table public.documents
  add constraint documents_active_version_fk
  foreign key (workspace_id, id, active_version)
  references public.document_versions (workspace_id, document_id, version)
  deferrable initially deferred;

create table public.document_chunks (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  document_id uuid not null,
  version_id uuid not null,
  chunk_index integer not null check (chunk_index >= 0),
  page_start integer check (page_start is null or page_start > 0),
  page_end integer check (page_end is null or page_end > 0),
  text text not null check (char_length(text) > 0),
  token_count integer not null check (token_count > 0),
  embedding extensions.vector(384),
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  check ((page_start is null) = (page_end is null)),
  check (page_start is null or page_end >= page_start),
  unique (version_id, chunk_index),
  unique (id, workspace_id, document_id),
  foreign key (workspace_id, document_id)
    references public.documents (workspace_id, id) on delete cascade,
  foreign key (version_id, workspace_id, document_id)
    references public.document_versions (id, workspace_id, document_id) on delete cascade
);
create index document_chunks_document_idx on public.document_chunks (document_id, version_id);

create table public.conversations (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references public.workspaces (id) on delete cascade,
  user_id uuid not null references auth.users (id) on delete cascade,
  title text not null default 'New conversation' check (char_length(title) between 1 and 200),
  created_at timestamptz not null default now(),
  unique (workspace_id, id)
);
create index conversations_workspace_user_idx on public.conversations (workspace_id, user_id, created_at desc);

create table public.messages (
  id uuid primary key default gen_random_uuid(),
  conversation_id uuid not null,
  workspace_id uuid not null,
  role text not null check (role in ('user', 'assistant')),
  content text not null,
  model text,
  request_id text,
  state text not null default 'complete'
    check (state in ('pending', 'complete', 'failed', 'interrupted')),
  latency_ms integer check (latency_ms is null or latency_ms >= 0),
  created_at timestamptz not null default now(),
  unique (workspace_id, id),
  foreign key (workspace_id, conversation_id)
    references public.conversations (workspace_id, id) on delete cascade
);
create index messages_conversation_created_idx on public.messages (conversation_id, created_at);

create table public.message_sources (
  id uuid primary key default gen_random_uuid(),
  message_id uuid not null,
  workspace_id uuid not null,
  document_id uuid,
  version_id uuid,
  chunk_id uuid,
  page_start integer check (page_start is null or page_start > 0),
  page_end integer check (page_end is null or page_end > 0),
  citation_label text not null check (char_length(citation_label) between 1 and 32),
  excerpt text not null check (char_length(excerpt) <= 4000),
  created_at timestamptz not null default now(),
  check ((page_start is null) = (page_end is null)),
  check (page_start is null or page_end >= page_start),
  foreign key (workspace_id, message_id)
    references public.messages (workspace_id, id) on delete cascade,
  foreign key (workspace_id, document_id)
    references public.documents (workspace_id, id) on delete cascade,
  foreign key (chunk_id, workspace_id, document_id)
    references public.document_chunks (id, workspace_id, document_id) on delete set null (chunk_id)
);
create index message_sources_message_idx on public.message_sources (message_id);

create table public.feedback (
  id uuid primary key default gen_random_uuid(),
  message_id uuid not null,
  workspace_id uuid not null,
  user_id uuid not null references auth.users (id) on delete cascade,
  rating smallint not null check (rating in (-1, 1)),
  comment text check (comment is null or char_length(comment) <= 2000),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (message_id, user_id),
  foreign key (workspace_id, message_id)
    references public.messages (workspace_id, id) on delete cascade
);

-- ---------------------------------------------------------------------------
-- Operational tables (private schema, not exposed through PostgREST)
-- ---------------------------------------------------------------------------

create table private.ingestion_jobs (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  document_id uuid not null,
  version_id uuid not null,
  state text not null default 'pending'
    check (state in ('pending', 'running', 'succeeded', 'failed', 'cancelled')),
  attempts integer not null default 0 check (attempts >= 0),
  max_attempts integer not null default 3 check (max_attempts >= 1),
  lease_owner text,
  lease_expires_at timestamptz,
  heartbeat_at timestamptz,
  safe_error_code text,
  idempotency_key text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (document_id, version_id, idempotency_key),
  foreign key (workspace_id, document_id)
    references public.documents (workspace_id, id) on delete cascade,
  foreign key (version_id, workspace_id, document_id)
    references public.document_versions (id, workspace_id, document_id) on delete cascade
);
create index ingestion_jobs_state_idx on private.ingestion_jobs (state, created_at);
create index ingestion_jobs_document_idx on private.ingestion_jobs (document_id);

create table private.outbox_events (
  id uuid primary key default gen_random_uuid(),
  job_id uuid not null references private.ingestion_jobs (id) on delete cascade,
  event_type text not null default 'ingestion.requested',
  publish_status text not null default 'pending'
    check (publish_status in ('pending', 'published', 'failed')),
  attempts integer not null default 0 check (attempts >= 0),
  available_at timestamptz not null default now(),
  lease_expires_at timestamptz,
  published_at timestamptz,
  last_error_code text,
  created_at timestamptz not null default now()
);
create index outbox_events_pending_idx on private.outbox_events (publish_status, available_at);

-- ---------------------------------------------------------------------------
-- Authorization helpers (security definer, explicit search_path)
-- ---------------------------------------------------------------------------

create or replace function private.is_workspace_member(target_workspace uuid)
returns boolean
language sql
stable
security definer
set search_path = public, pg_temp
as $$
  select exists (
    select 1
    from public.workspace_members wm
    where wm.workspace_id = target_workspace
      and wm.user_id = auth.uid()
  );
$$;

create or replace function private.has_workspace_role(target_workspace uuid, allowed_roles text[])
returns boolean
language sql
stable
security definer
set search_path = public, pg_temp
as $$
  select exists (
    select 1
    from public.workspace_members wm
    where wm.workspace_id = target_workspace
      and wm.user_id = auth.uid()
      and wm.role = any(allowed_roles)
  );
$$;

create or replace function private.is_conversation_owner(target_conversation uuid)
returns boolean
language sql
stable
security definer
set search_path = public, pg_temp
as $$
  select exists (
    select 1
    from public.conversations c
    where c.id = target_conversation
      and c.user_id = auth.uid()
      and private.is_workspace_member(c.workspace_id)
  );
$$;

create or replace function private.storage_path_workspace_id(object_name text)
returns uuid
language plpgsql
immutable
set search_path = public, pg_temp
as $$
declare
  parts text[];
  candidate text;
begin
  parts := storage.foldername(object_name);
  if parts is null or array_length(parts, 1) < 1 then
    return null;
  end if;
  candidate := parts[1];
  if candidate !~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' then
    return null;
  end if;
  return candidate::uuid;
exception
  when others then
    return null;
end;
$$;

revoke all on function private.is_workspace_member(uuid) from public, anon;
revoke all on function private.has_workspace_role(uuid, text[]) from public, anon;
revoke all on function private.is_conversation_owner(uuid) from public, anon;
revoke all on function private.storage_path_workspace_id(text) from public, anon;
grant execute on function private.is_workspace_member(uuid) to authenticated, service_role;
grant execute on function private.has_workspace_role(uuid, text[]) to authenticated, service_role;
grant execute on function private.is_conversation_owner(uuid) to authenticated, service_role;
grant execute on function private.storage_path_workspace_id(text) to authenticated, service_role;

create or replace function public.create_workspace(workspace_name text)
returns uuid
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  caller uuid := auth.uid();
  cleaned text := btrim(coalesce(workspace_name, ''));
  new_workspace_id uuid;
begin
  if caller is null then
    raise exception 'authentication required' using errcode = '28000';
  end if;
  if char_length(cleaned) < 1 or char_length(cleaned) > 120 then
    raise exception 'workspace name must be between 1 and 120 characters' using errcode = '22023';
  end if;

  insert into public.workspaces (name, created_by)
  values (cleaned, caller)
  returning id into new_workspace_id;

  insert into public.workspace_members (workspace_id, user_id, role)
  values (new_workspace_id, caller, 'owner');

  return new_workspace_id;
end;
$$;

revoke all on function public.create_workspace(text) from public, anon;
grant execute on function public.create_workspace(text) to authenticated;

-- ---------------------------------------------------------------------------
-- Row Level Security
-- ---------------------------------------------------------------------------

alter table public.workspaces enable row level security;
alter table public.workspace_members enable row level security;
alter table public.documents enable row level security;
alter table public.document_versions enable row level security;
alter table public.document_chunks enable row level security;
alter table public.conversations enable row level security;
alter table public.messages enable row level security;
alter table public.message_sources enable row level security;
alter table public.feedback enable row level security;

create policy workspaces_select_member on public.workspaces
  for select to authenticated
  using (private.is_workspace_member(id));

create policy workspaces_update_owner on public.workspaces
  for update to authenticated
  using (private.has_workspace_role(id, array['owner']))
  with check (private.has_workspace_role(id, array['owner']));

create policy workspaces_delete_owner on public.workspaces
  for delete to authenticated
  using (private.has_workspace_role(id, array['owner']));

create policy workspace_members_select_member on public.workspace_members
  for select to authenticated
  using (private.is_workspace_member(workspace_id));

create policy workspace_members_insert_owner on public.workspace_members
  for insert to authenticated
  with check (private.has_workspace_role(workspace_id, array['owner']));

create policy workspace_members_update_owner on public.workspace_members
  for update to authenticated
  using (private.has_workspace_role(workspace_id, array['owner']))
  with check (private.has_workspace_role(workspace_id, array['owner']));

create policy workspace_members_delete_owner on public.workspace_members
  for delete to authenticated
  using (private.has_workspace_role(workspace_id, array['owner']));

create policy documents_select_member on public.documents
  for select to authenticated
  using (private.is_workspace_member(workspace_id));

create policy documents_insert_writer on public.documents
  for insert to authenticated
  with check (
    private.has_workspace_role(workspace_id, array['owner', 'member'])
    and uploaded_by = auth.uid()
  );

create policy documents_update_writer on public.documents
  for update to authenticated
  using (private.has_workspace_role(workspace_id, array['owner', 'member']))
  with check (private.has_workspace_role(workspace_id, array['owner', 'member']));

create policy documents_delete_writer on public.documents
  for delete to authenticated
  using (private.has_workspace_role(workspace_id, array['owner', 'member']));

create policy document_versions_select_member on public.document_versions
  for select to authenticated
  using (private.is_workspace_member(workspace_id));

create policy document_versions_insert_writer on public.document_versions
  for insert to authenticated
  with check (private.has_workspace_role(workspace_id, array['owner', 'member']));

create policy document_versions_update_writer on public.document_versions
  for update to authenticated
  using (private.has_workspace_role(workspace_id, array['owner', 'member']))
  with check (private.has_workspace_role(workspace_id, array['owner', 'member']));

create policy document_versions_delete_writer on public.document_versions
  for delete to authenticated
  using (private.has_workspace_role(workspace_id, array['owner', 'member']));

create policy document_chunks_select_member on public.document_chunks
  for select to authenticated
  using (private.is_workspace_member(workspace_id));

create policy document_chunks_insert_writer on public.document_chunks
  for insert to authenticated
  with check (private.has_workspace_role(workspace_id, array['owner', 'member']));

create policy document_chunks_update_writer on public.document_chunks
  for update to authenticated
  using (private.has_workspace_role(workspace_id, array['owner', 'member']))
  with check (private.has_workspace_role(workspace_id, array['owner', 'member']));

create policy document_chunks_delete_writer on public.document_chunks
  for delete to authenticated
  using (private.has_workspace_role(workspace_id, array['owner', 'member']));

create policy conversations_select_owner on public.conversations
  for select to authenticated
  using (user_id = auth.uid() and private.is_workspace_member(workspace_id));

create policy conversations_insert_member on public.conversations
  for insert to authenticated
  with check (
    user_id = auth.uid()
    and private.is_workspace_member(workspace_id)
  );

create policy conversations_update_owner on public.conversations
  for update to authenticated
  using (user_id = auth.uid() and private.is_workspace_member(workspace_id))
  with check (user_id = auth.uid() and private.is_workspace_member(workspace_id));

create policy conversations_delete_owner on public.conversations
  for delete to authenticated
  using (user_id = auth.uid() and private.is_workspace_member(workspace_id));

create policy messages_select_owner on public.messages
  for select to authenticated
  using (private.is_conversation_owner(conversation_id));

create policy messages_insert_owner on public.messages
  for insert to authenticated
  with check (private.is_conversation_owner(conversation_id));

create policy messages_update_owner on public.messages
  for update to authenticated
  using (private.is_conversation_owner(conversation_id))
  with check (private.is_conversation_owner(conversation_id));

create policy messages_delete_owner on public.messages
  for delete to authenticated
  using (private.is_conversation_owner(conversation_id));

create policy message_sources_select_owner on public.message_sources
  for select to authenticated
  using (
    exists (
      select 1
      from public.messages m
      where m.workspace_id = message_sources.workspace_id
        and m.id = message_sources.message_id
        and private.is_conversation_owner(m.conversation_id)
    )
  );

create policy message_sources_insert_owner on public.message_sources
  for insert to authenticated
  with check (
    exists (
      select 1
      from public.messages m
      where m.workspace_id = message_sources.workspace_id
        and m.id = message_sources.message_id
        and private.is_conversation_owner(m.conversation_id)
    )
  );

create policy message_sources_delete_owner on public.message_sources
  for delete to authenticated
  using (
    exists (
      select 1
      from public.messages m
      where m.workspace_id = message_sources.workspace_id
        and m.id = message_sources.message_id
        and private.is_conversation_owner(m.conversation_id)
    )
  );

create policy feedback_select_owner on public.feedback
  for select to authenticated
  using (
    user_id = auth.uid()
    and exists (
      select 1
      from public.messages m
      where m.workspace_id = feedback.workspace_id
        and m.id = feedback.message_id
        and private.is_conversation_owner(m.conversation_id)
    )
  );

create policy feedback_insert_owner on public.feedback
  for insert to authenticated
  with check (
    user_id = auth.uid()
    and exists (
      select 1
      from public.messages m
      where m.workspace_id = feedback.workspace_id
        and m.id = feedback.message_id
        and private.is_conversation_owner(m.conversation_id)
    )
  );

create policy feedback_update_owner on public.feedback
  for update to authenticated
  using (user_id = auth.uid())
  with check (user_id = auth.uid());

create policy feedback_delete_owner on public.feedback
  for delete to authenticated
  using (user_id = auth.uid());

-- Explicit table grants (least privilege for anon).
revoke all on all tables in schema public from anon;
grant select, insert, update, delete on
  public.workspaces,
  public.workspace_members,
  public.documents,
  public.document_versions,
  public.document_chunks,
  public.conversations,
  public.messages,
  public.message_sources,
  public.feedback
to authenticated;

revoke all on all tables in schema private from anon, authenticated;

-- ---------------------------------------------------------------------------
-- Private Storage bucket and object policies
-- ---------------------------------------------------------------------------

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
  'documents',
  'documents',
  false,
  20971520,
  array['application/pdf', 'text/plain', 'text/markdown']
)
on conflict (id) do nothing;

create policy storage_documents_select_member on storage.objects
  for select to authenticated
  using (
    bucket_id = 'documents'
    and private.is_workspace_member(private.storage_path_workspace_id(name))
  );

create policy storage_documents_insert_writer on storage.objects
  for insert to authenticated
  with check (
    bucket_id = 'documents'
    and private.has_workspace_role(
      private.storage_path_workspace_id(name),
      array['owner', 'member']
    )
    and name ~* '^[0-9a-f-]{36}/[0-9a-f-]{36}/[0-9a-f-]{36}/original\.(pdf|txt|md)$'
    and exists (
      select 1
      from public.documents d
      where d.id::text = split_part(objects.name, '/', 2)
        and d.workspace_id = private.storage_path_workspace_id(objects.name)
        and d.uploaded_by = auth.uid()
    )
  );

create policy storage_documents_delete_writer on storage.objects
  for delete to authenticated
  using (
    bucket_id = 'documents'
    and private.has_workspace_role(
      private.storage_path_workspace_id(name),
      array['owner', 'member']
    )
  );
