-- Phase 3: authorized vector retrieval, conversation persistence and feedback RPCs.

create or replace function public.match_document_chunks(
  p_workspace_id uuid,
  p_query_embedding text,
  p_document_ids uuid[] default null,
  p_top_k integer default 8,
  p_min_similarity double precision default 0.0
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
  similarity double precision
)
language plpgsql
stable
security definer
set search_path = public, extensions, private, pg_temp
as $$
declare
  query_vector extensions.vector(384);
  limit_count integer := greatest(least(coalesce(p_top_k, 8), 20), 1);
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

  -- Every explicitly requested document must belong to the workspace.
  if p_document_ids is not null and cardinality(p_document_ids) > 0 then
    if exists (
      select 1
      from unnest(p_document_ids) as requested(document_id)
      where not exists (
        select 1
        from public.documents d2
        where d2.id = requested.document_id
          and d2.workspace_id = p_workspace_id
      )
    ) then
      return;
    end if;
  end if;

  return query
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
    (1 - (c.embedding <=> query_vector))::double precision as similarity
  from public.document_chunks c
  join public.documents d
    on d.workspace_id = c.workspace_id
   and d.id = c.document_id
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
  order by c.embedding <=> query_vector asc
  limit limit_count;
end;
$$;

create or replace function public.verify_accessible_chunks(
  p_workspace_id uuid,
  p_chunk_ids uuid[]
)
returns setof uuid
language plpgsql
stable
security definer
set search_path = public, extensions, private, pg_temp
as $$
begin
  if auth.uid() is null or not private.is_workspace_member(p_workspace_id) then
    return;
  end if;
  if p_chunk_ids is null or cardinality(p_chunk_ids) = 0 then
    return;
  end if;

  return query
  select c.id
  from public.document_chunks c
  join public.documents d
    on d.workspace_id = c.workspace_id
   and d.id = c.document_id
  join public.document_versions dv
    on dv.id = c.version_id
   and dv.workspace_id = c.workspace_id
   and dv.document_id = c.document_id
  where c.workspace_id = p_workspace_id
    and c.id = any(p_chunk_ids)
    and d.status = 'ready'
    and d.active_version is not null
    and dv.version = d.active_version;
end;
$$;

create or replace function public.create_conversation(
  p_workspace_id uuid,
  p_title text default 'New conversation'
)
returns jsonb
language plpgsql
security definer
set search_path = public, private, pg_temp
as $$
declare
  caller uuid := auth.uid();
  cleaned text := btrim(coalesce(p_title, 'New conversation'));
  new_id uuid;
  created timestamptz;
begin
  if caller is null then
    return jsonb_build_object('ok', false, 'error', 'unauthorized');
  end if;
  if not private.is_workspace_member(p_workspace_id) then
    return jsonb_build_object('ok', false, 'error', 'not_found');
  end if;
  if char_length(cleaned) < 1 or char_length(cleaned) > 200 then
    return jsonb_build_object('ok', false, 'error', 'invalid_title');
  end if;

  insert into public.conversations (workspace_id, user_id, title)
  values (p_workspace_id, caller, cleaned)
  returning id, created_at into new_id, created;

  return jsonb_build_object(
    'ok', true,
    'id', new_id::text,
    'workspace_id', p_workspace_id::text,
    'user_id', caller::text,
    'title', cleaned,
    'created_at', created
  );
end;
$$;

create or replace function public.save_user_message(
  p_conversation_id uuid,
  p_content text,
  p_client_request_id text default null
)
returns jsonb
language plpgsql
security definer
set search_path = public, private, pg_temp
as $$
declare
  caller uuid := auth.uid();
  conv public.conversations%rowtype;
  new_id uuid;
  created timestamptz;
begin
  if caller is null then
    return jsonb_build_object('ok', false, 'error', 'unauthorized');
  end if;

  select * into conv from public.conversations where id = p_conversation_id;
  if not found
     or conv.user_id <> caller
     or not private.is_workspace_member(conv.workspace_id) then
    return jsonb_build_object('ok', false, 'error', 'not_found');
  end if;

  if p_content is null or char_length(btrim(p_content)) < 1
     or char_length(p_content) > 4000 then
    return jsonb_build_object('ok', false, 'error', 'invalid_content');
  end if;

  insert into public.messages (
    conversation_id, workspace_id, role, content, request_id, state
  )
  values (
    conv.id, conv.workspace_id, 'user', btrim(p_content),
    left(coalesce(p_client_request_id, ''), 128), 'complete'
  )
  returning id, created_at into new_id, created;

  return jsonb_build_object(
    'ok', true,
    'id', new_id::text,
    'workspace_id', conv.workspace_id::text,
    'conversation_id', conv.id::text,
    'created_at', created
  );
end;
$$;

create or replace function public.save_assistant_answer(
  p_conversation_id uuid,
  p_content text,
  p_model text,
  p_request_id text,
  p_state text,
  p_latency_ms integer,
  p_sources jsonb default '[]'::jsonb
)
returns jsonb
language plpgsql
security definer
set search_path = public, private, pg_temp
as $$
declare
  caller uuid := auth.uid();
  conv public.conversations%rowtype;
  message_id uuid;
  created timestamptz;
  src jsonb;
begin
  if caller is null then
    return jsonb_build_object('ok', false, 'error', 'unauthorized');
  end if;

  select * into conv from public.conversations where id = p_conversation_id;
  if not found
     or conv.user_id <> caller
     or not private.is_workspace_member(conv.workspace_id) then
    return jsonb_build_object('ok', false, 'error', 'not_found');
  end if;

  if p_state not in ('complete', 'failed', 'interrupted') then
    return jsonb_build_object('ok', false, 'error', 'invalid_state');
  end if;
  if p_content is null or char_length(p_content) > 50000 then
    return jsonb_build_object('ok', false, 'error', 'invalid_content');
  end if;

  insert into public.messages (
    conversation_id, workspace_id, role, content, model, request_id, state, latency_ms
  )
  values (
    conv.id,
    conv.workspace_id,
    'assistant',
    p_content,
    left(coalesce(p_model, ''), 120),
    left(coalesce(p_request_id, ''), 128),
    p_state,
    greatest(coalesce(p_latency_ms, 0), 0)
  )
  returning id, created_at into message_id, created;

  if p_sources is not null and jsonb_typeof(p_sources) = 'array' then
    for src in select value from jsonb_array_elements(p_sources) loop
      insert into public.message_sources (
        message_id, workspace_id, document_id, version_id, chunk_id,
        page_start, page_end, citation_label, excerpt
      )
      values (
        message_id,
        conv.workspace_id,
        nullif(src ->> 'document_id', '')::uuid,
        nullif(src ->> 'version_id', '')::uuid,
        nullif(src ->> 'chunk_id', '')::uuid,
        nullif(src ->> 'page_start', '')::integer,
        nullif(src ->> 'page_end', '')::integer,
        left(coalesce(src ->> 'citation_label', 'S1'), 32),
        left(coalesce(src ->> 'excerpt', ''), 4000)
      );
    end loop;
  end if;

  return jsonb_build_object(
    'ok', true,
    'id', message_id::text,
    'workspace_id', conv.workspace_id::text,
    'conversation_id', conv.id::text,
    'created_at', created
  );
end;
$$;

create or replace function public.upsert_feedback(
  p_message_id uuid,
  p_rating integer,
  p_comment text default null
)
returns jsonb
language plpgsql
security definer
set search_path = public, private, pg_temp
as $$
declare
  caller uuid := auth.uid();
  msg public.messages%rowtype;
  conv public.conversations%rowtype;
  comment_clean text := nullif(btrim(coalesce(p_comment, '')), '');
  fb public.feedback%rowtype;
begin
  if caller is null then
    return jsonb_build_object('ok', false, 'error', 'unauthorized');
  end if;

  select * into msg from public.messages where id = p_message_id;
  if not found then
    return jsonb_build_object('ok', false, 'error', 'not_found');
  end if;
  select * into conv from public.conversations where id = msg.conversation_id;
  if not found
     or conv.user_id <> caller
     or not private.is_workspace_member(conv.workspace_id) then
    return jsonb_build_object('ok', false, 'error', 'not_found');
  end if;

  if p_rating is null or p_rating not in (-1, 1) then
    return jsonb_build_object('ok', false, 'error', 'invalid_rating');
  end if;
  if comment_clean is not null and char_length(comment_clean) > 2000 then
    return jsonb_build_object('ok', false, 'error', 'invalid_comment');
  end if;

  insert into public.feedback (message_id, workspace_id, user_id, rating, comment)
  values (msg.id, msg.workspace_id, caller, p_rating, comment_clean)
  on conflict (message_id, user_id)
  do update set
    rating = excluded.rating,
    comment = excluded.comment,
    updated_at = now()
  returning * into fb;

  return jsonb_build_object(
    'ok', true,
    'id', fb.id::text,
    'message_id', fb.message_id::text,
    'rating', fb.rating,
    'comment', fb.comment,
    'updated_at', fb.updated_at
  );
end;
$$;

revoke all on function public.match_document_chunks(uuid, text, uuid[], integer, double precision) from public, anon;
revoke all on function public.verify_accessible_chunks(uuid, uuid[]) from public, anon;
revoke all on function public.create_conversation(uuid, text) from public, anon;
revoke all on function public.save_user_message(uuid, text, text) from public, anon;
revoke all on function public.save_assistant_answer(uuid, text, text, text, text, integer, jsonb) from public, anon;
revoke all on function public.upsert_feedback(uuid, integer, text) from public, anon;

grant execute on function public.match_document_chunks(uuid, text, uuid[], integer, double precision) to authenticated;
grant execute on function public.verify_accessible_chunks(uuid, uuid[]) to authenticated;
grant execute on function public.create_conversation(uuid, text) to authenticated;
grant execute on function public.save_user_message(uuid, text, text) to authenticated;
grant execute on function public.save_assistant_answer(uuid, text, text, text, text, integer, jsonb) to authenticated;
grant execute on function public.upsert_feedback(uuid, integer, text) to authenticated;
