-- REVIEW ONLY: after recovery transaction draft. No scheduler change here.
-- One heartbeat row; an empty table deliberately means recovery is unavailable.
create table public.board_sense_recovery_cleanup_health (
  singleton boolean primary key check (singleton),
  last_success timestamptz not null,
  last_purged integer not null check (last_purged between 0 and 100)
);
alter table public.board_sense_recovery_cleanup_health enable row level security;
revoke all on public.board_sense_recovery_cleanup_health from public,anon,authenticated,service_role;
grant select,insert,update on public.board_sense_recovery_cleanup_health to service_role;

-- Update the heartbeat only if the actual cleanup call succeeds.
create function public.run_board_sense_recovery_cleanup() returns integer
language plpgsql security invoker set search_path='' as $$
declare n integer;
begin
  n := public.purge_board_sense_recovery_reports(100);
  insert into public.board_sense_recovery_cleanup_health(singleton,last_success,last_purged)
    values(true,clock_timestamp(),n)
    on conflict(singleton) do update set last_success=excluded.last_success,last_purged=excluded.last_purged;
  return n;
end; $$;

-- A fresh successful run AND no expired backlog older than two minutes.
-- This condition gates new completions, never reads of still-valid reports.
create function public.board_sense_recovery_ready() returns boolean
language plpgsql security invoker set search_path='' as $$
declare t timestamptz:=clock_timestamp();
begin
  return exists (
    select 1 from public.board_sense_recovery_cleanup_health h
    where h.singleton and h.last_success<=t and h.last_success>t-interval '2 minutes'
  ) and not exists (
    select 1 from public.board_sense_recovery_reports r
    where r.expires_at<=t-interval '2 minutes'
  );
end; $$;

revoke all on function public.run_board_sense_recovery_cleanup(),public.board_sense_recovery_ready()
from public,anon,authenticated;
grant execute on function public.run_board_sense_recovery_cleanup(),public.board_sense_recovery_ready()
to service_role;

create or replace function public.complete_board_sense_case_with_report(
  p_case_id uuid,p_visitor_hash text,p_photo_fingerprint text,p_limit integer,
  p_receipt_hash text,p_sealed_report bytea
) returns boolean
language plpgsql security invoker set search_path='' as $$
declare
  d date := (now() at time zone 'UTC')::date;
  r public.board_sense_case_reservations%rowtype;
  finished timestamptz;
begin
  if p_case_id is null or p_visitor_hash is null or p_visitor_hash !~ '^[0-9a-f]{32}$'
    or p_photo_fingerprint is null or p_photo_fingerprint !~ '^[0-9a-f]{64}$'
    or p_limit is null or p_limit not between 1 and 100
    or p_receipt_hash is null or p_receipt_hash !~ '^[0-9a-f]{64}$'
    or p_sealed_report is null or octet_length(p_sealed_report) not between 32 and 16777248
    or substring(p_sealed_report from 1 for 4) <> decode('53524631','hex')
  then return false; end if;

  -- Same ordering as the existing reserve/claim/complete paths.
  perform public.lock_board_sense_capacity(p_visitor_hash,d);
  select * into r from public.board_sense_case_reservations
    where case_id=p_case_id and visitor_hash=p_visitor_hash
      and photo_fingerprint=p_photo_fingerprint for update;
  if not found then return false; end if;
  if r.state not in ('processing','confirmation_processing')
    or r.recovery_receipt_hash is not null or r.usage_date<>d
    or d<>(clock_timestamp() at time zone 'UTC')::date
    or r.expires_at<=clock_timestamp()
  then return false; end if;

  if exists (select 1 from public.board_sense_case_reservations
    where visitor_hash=p_visitor_hash and recovery_receipt_hash=p_receipt_hash)
  then return false; end if;

  if public.board_sense_recovery_ready() is distinct from true then return false; end if;

  -- The precheck above is essential: legacy complete returns true for an
  -- already-completed case, which must not permit attaching/replacing a report.
  if public.complete_board_sense_case(p_case_id,p_visitor_hash,p_photo_fingerprint,p_limit)
      is distinct from true then return false; end if;
  -- Recheck after accounting so a newly stale cleanup service rolls back the charge.
  if public.board_sense_recovery_ready() is distinct from true then
    raise exception 'Recovery cleanup unavailable';
  end if;
  finished := clock_timestamp();
  if d<>(finished at time zone 'UTC')::date then
    raise exception 'Case recovery completion crossed usage day';
  end if;

  update public.board_sense_case_reservations
    set recovery_receipt_hash=p_receipt_hash where case_id=p_case_id;
  insert into public.board_sense_recovery_reports
    (case_id,visitor_hash,receipt_hash,sealed_report,completed_at,expires_at)
    values(p_case_id,p_visitor_hash,p_receipt_hash,p_sealed_report,finished,
      finished+interval '15 minutes');
  -- Do not catch storage failures here. An insert/constraint error aborts the
  -- entire statement/transaction, including the allowance and state change.
  return true;
end; $$;


revoke all on function public.complete_board_sense_case_with_report(uuid,text,text,integer,text,bytea)
from public,anon,authenticated;
grant execute on function public.complete_board_sense_case_with_report(uuid,text,text,integer,text,bytea)
to service_role;

