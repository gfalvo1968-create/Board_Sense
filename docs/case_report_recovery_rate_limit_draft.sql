-- REVIEW ONLY. Install after recovery transaction and health drafts.
-- Fixed UTC-minute admission: 5 per visitor and 30 globally. All admitted
-- lookups count, even if the supplied receipt has no matching report.
-- Only short-lived salted visitor hashes and counts, never receipts or payloads.
create table public.board_sense_recovery_request_windows (
  window_start timestamptz not null,
  bucket text not null check (bucket='global' or bucket ~ '^[0-9a-f]{32}$'),
  request_count integer not null check (
    request_count between 1 and (case when bucket='global' then 30 else 5 end)),
  primary key(window_start,bucket)
);
alter table public.board_sense_recovery_request_windows enable row level security;
revoke all on public.board_sense_recovery_request_windows from public,anon,authenticated,service_role;
grant select,insert,update,delete on public.board_sense_recovery_request_windows to service_role;

-- Delete bounded batches. The existing scheduled worker invokes this even
-- when there are no report reads; admission also clears old counters.
create function public.purge_board_sense_recovery_request_windows() returns integer
language plpgsql security invoker set search_path='' as $$
declare n integer;
begin
  with expired as (
    select w.window_start,w.bucket
    from public.board_sense_recovery_request_windows w
    where w.window_start<=clock_timestamp()-interval '15 minutes'
    order by w.window_start,w.bucket limit 1000
  )
  delete from public.board_sense_recovery_request_windows w using expired e
    where w.window_start=e.window_start and w.bucket=e.bucket;
  get diagnostics n = row_count;
  return n;
end; $$;

create function public.claim_board_sense_recovery_request(p_visitor_hash text) returns boolean
language plpgsql security invoker set search_path='' as $$
declare
  t timestamptz;
  global_count integer;
  visitor_count integer;
begin
  if p_visitor_hash is null or p_visitor_hash !~ '^[0-9a-f]{32}$' then
    return false;
  end if;
  -- One distinct shared lock, no interaction with the allowance ledger.
  -- A concurrent API replica uses the same DB lock and counters. Select
  -- time after lock acquisition rather than using a stale transaction time.
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
    'board-sense-recovery-request-admission-v1',0));
  t:=date_trunc('minute',clock_timestamp());
  select coalesce(max(request_count),0) into global_count
    from public.board_sense_recovery_request_windows
    where window_start=t and bucket='global';
  if global_count>=30 then return false; end if;
  select coalesce(max(request_count),0) into visitor_count
    from public.board_sense_recovery_request_windows
    where window_start=t and bucket=p_visitor_hash;
  if visitor_count>=5 then return false; end if;

  -- Bound stale metadata even during a scheduled cleanup outage.
  perform public.purge_board_sense_recovery_request_windows();
  insert into public.board_sense_recovery_request_windows as w(window_start,bucket,request_count)
    values(t,'global',1),(t,p_visitor_hash,1)
    on conflict(window_start,bucket) do update set request_count=w.request_count+1;
  return true;
end; $$;

-- The API must use only this rate-limited lookup, not the earlier internal
-- read RPC. Count requests before checking whether a report exists.
-- A denied request never discloses report existence.
create function public.read_board_sense_recovery_report_limited(p_visitor_hash text,p_receipt_hash text)
returns table(admitted boolean,case_id uuid,sealed_report bytea)
language plpgsql security invoker set search_path='' as $$
begin
  if p_receipt_hash is null or p_receipt_hash !~ '^[0-9a-f]{64}$' then
    return query select false,null::uuid,null::bytea;
    return;
  end if;
  if public.claim_board_sense_recovery_request(p_visitor_hash) is distinct from true then
    return query select false,null::uuid,null::bytea;
    return;
  end if;
  return query
    select true,r.case_id,r.sealed_report
    from public.read_board_sense_recovery_report(p_visitor_hash,p_receipt_hash) r;
  if not found then return query select true,null::uuid,null::bytea; end if;
end; $$;

-- Extend the already scheduled heartbeat worker; its recorded report count
-- remains a count of reports, not rate metadata. Failure prevents heartbeat.
create or replace function public.run_board_sense_recovery_cleanup() returns integer
language plpgsql security invoker set search_path='' as $$
declare n integer;
begin
  n:=public.purge_board_sense_recovery_reports(100);
  perform public.purge_board_sense_recovery_request_windows();
  insert into public.board_sense_recovery_cleanup_health(singleton,last_success,last_purged)
    values(true,clock_timestamp(),n)
    on conflict(singleton) do update set last_success=excluded.last_success,last_purged=excluded.last_purged;
  return n;
end; $$;

revoke all on function public.purge_board_sense_recovery_request_windows(),
  public.claim_board_sense_recovery_request(text),
  public.read_board_sense_recovery_report_limited(text,text),
  public.run_board_sense_recovery_cleanup()
  from public,anon,authenticated;
grant execute on function public.purge_board_sense_recovery_request_windows(),
  public.claim_board_sense_recovery_request(text),
  public.read_board_sense_recovery_report_limited(text,text),
  public.run_board_sense_recovery_cleanup()
  to service_role;
