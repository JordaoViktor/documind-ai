-- Workspace deletion guard: owner-only, cancel work, return storage keys to clean.

create or replace function public.begin_workspace_deletion(p_workspace_id uuid)
returns jsonb
language plpgsql
security definer
set search_path = public, private, pg_temp
as $$
declare
  caller uuid := auth.uid();
  keys jsonb;
begin
  if caller is null then
    return jsonb_build_object('ok', false, 'error', 'unauthorized');
  end if;

  if not exists (select 1 from public.workspaces where id = p_workspace_id) then
    return jsonb_build_object('ok', false, 'error', 'not_found');
  end if;

  if not exists (
    select 1 from public.workspace_members
    where workspace_id = p_workspace_id
      and user_id = caller
      and role = 'owner'
  ) then
    return jsonb_build_object('ok', false, 'error', 'forbidden');
  end if;

  update public.documents
  set status = 'deleting', updated_at = now()
  where workspace_id = p_workspace_id
    and status <> 'deleting';

  update private.ingestion_jobs
  set state = 'cancelled',
      lease_owner = null,
      lease_expires_at = null,
      updated_at = now()
  where workspace_id = p_workspace_id
    and state in ('pending', 'running');

  update private.outbox_events e
  set publish_status = 'cancelled',
      lease_expires_at = null,
      last_error_code = 'workspace_deleting'
  from private.ingestion_jobs j
  where e.job_id = j.id
    and j.workspace_id = p_workspace_id
    and e.publish_status in ('pending', 'failed');

  select coalesce(jsonb_agg(d.storage_key order by d.storage_key), '[]'::jsonb)
  into keys
  from public.documents d
  where d.workspace_id = p_workspace_id;

  return jsonb_build_object(
    'ok', true,
    'workspace_id', p_workspace_id::text,
    'storage_keys', keys
  );
end;
$$;

revoke all on function public.begin_workspace_deletion(uuid) from public, anon;
grant execute on function public.begin_workspace_deletion(uuid) to authenticated;
