-- Phase 5: stale lease reconciliation for jobs and outbox events.

create or replace function private.reconcile_stale_leases(p_batch integer default 100)
returns jsonb
language plpgsql
security definer
set search_path = public, private, pg_temp
as $$
declare
  v_batch integer := greatest(least(coalesce(p_batch, 100), 1000), 1);
  j private.ingestion_jobs%rowtype;
  o private.outbox_events%rowtype;
  doc public.documents%rowtype;
  retried integer := 0;
  failed integer := 0;
  cancelled integer := 0;
  requeued integer := 0;
begin
  for j in
    select *
    from private.ingestion_jobs
    where state = 'running'
      and (lease_expires_at is null or lease_expires_at < now())
    order by updated_at asc
    limit v_batch
    for update skip locked
  loop
    select * into doc
    from public.documents
    where id = j.document_id and workspace_id = j.workspace_id
    for update;

    if not found or doc.status = 'deleting' then
      update private.ingestion_jobs
      set state = 'cancelled', lease_owner = null, lease_expires_at = null, updated_at = now()
      where id = j.id;
      cancelled := cancelled + 1;
      continue;
    end if;

    if j.attempts < j.max_attempts then
      update private.ingestion_jobs
      set state = 'pending',
          lease_owner = null,
          lease_expires_at = null,
          safe_error_code = 'lease_expired',
          updated_at = now()
      where id = j.id;
      update public.documents
      set status = 'queued', safe_error_code = 'lease_expired', updated_at = now()
      where id = doc.id;
      insert into private.outbox_events (job_id, event_type, available_at)
      values (j.id, 'ingestion.retry', now());
      retried := retried + 1;
    else
      update private.ingestion_jobs
      set state = 'failed',
          lease_owner = null,
          lease_expires_at = null,
          safe_error_code = 'lease_expired',
          updated_at = now()
      where id = j.id;
      update public.documents
      set status = 'failed', safe_error_code = 'lease_expired', updated_at = now()
      where id = doc.id;
      failed := failed + 1;
    end if;
  end loop;

  for o in
    select *
    from private.outbox_events
    where publish_status in ('pending', 'failed')
      and lease_expires_at is not null
      and lease_expires_at < now()
    order by available_at asc
    limit v_batch
    for update skip locked
  loop
    update private.outbox_events
    set lease_expires_at = null
    where id = o.id;
    requeued := requeued + 1;
  end loop;

  return jsonb_build_object(
    'jobs_retried', retried,
    'jobs_failed', failed,
    'jobs_cancelled', cancelled,
    'outbox_requeued', requeued
  );
end;
$$;

revoke all on function private.reconcile_stale_leases(integer) from public, anon, authenticated;
grant execute on function private.reconcile_stale_leases(integer) to service_role;
