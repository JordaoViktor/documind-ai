-- Phase 3 follow-up: bind feedback writes to the workspace in the request path.

drop function if exists public.upsert_feedback(uuid, integer, text);

create or replace function public.upsert_feedback(
  p_workspace_id uuid,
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

  select * into msg
  from public.messages
  where id = p_message_id and workspace_id = p_workspace_id;
  if not found then
    return jsonb_build_object('ok', false, 'error', 'not_found');
  end if;
  select * into conv
  from public.conversations
  where id = msg.conversation_id and workspace_id = p_workspace_id;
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

revoke all on function public.upsert_feedback(uuid, uuid, integer, text) from public, anon;
grant execute on function public.upsert_feedback(uuid, uuid, integer, text) to authenticated;
