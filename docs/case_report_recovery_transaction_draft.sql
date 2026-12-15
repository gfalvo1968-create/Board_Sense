-- REVIEW ONLY: install after the existing reservation/shared-claim drafts
-- on disposable PostgreSQL. No live migration or scheduler in this file.

-- A digest stays with its reservation while the reservation is retained.
-- This prevents receipt reuse even after the temporary ciphertext is purged.
alter table public.board_sense_case_reservations
  add column recovery_receipt_hash text
    check (recovery_receipt_hash ~ '^[0-9a-f]{64}$');
create unique index board_sense_case_recovery_receipt_idx
  on public.board_sense_case_reservations(visitor_hash,recovery_receipt_hash)
  where recovery_receipt_hash is not null;

create table public.board_sense_recovery_reports (
  case_id uuid primary key references public.board_sense_case_reservations(case_id) on delete restrict,
  visitor_hash text not null check (visitor_hash ~ '^[0-9a-f]{32}$'),
  receipt_hash text not null check (receipt_hash ~ '^[0-9a-f]{64}$'),
  sealed_report bytea not null check (
    octet_length(sealed_report) between 32 and 16777248
    and substring(sealed_report from 1 for 4) = decode('53524631','hex')
  ),
  completed_at timestamptz not null,
  expires_at timestamptz not null,
  unique(visitor_hash,receipt_hash),
  check (expires_at = completed_at + interval '15 minutes')
);
create index board_sense_recovery_expiry_idx
  on public.board_sense_recovery_reports(expires_at);
alter table public.board_sense_recovery_reports enable row level security;
revoke all on public.board_sense_recovery_reports from public,anon,authenticated,service_role;
grant select,insert,delete on public.board_sense_recovery_reports to service_role;
-- No UPDATE grant; a report can never be replaced or its expiry extended by
-- the application role. Keep parent reservations until their report expires
-- and is purged; separate reservation retention must respect the FK.

create function public.complete_board_sense_case_with_report(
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

  -- The precheck above is essential: legacy complete returns true for an
  -- already-completed case, which must not permit attaching/replacing a report.
  if public.complete_board_sense_case(p_case_id,p_visitor_hash,p_photo_fingerprint,p_limit)
      is distinct from true then return false; end if;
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

create function public.read_board_sense_recovery_report(p_visitor_hash text,p_receipt_hash text)
returns table(case_id uuid,sealed_report bytea)
language sql security invoker set search_path='' as $$
  select s.case_id,s.sealed_report
  from public.board_sense_recovery_reports s
  join public.board_sense_case_reservations r
    on r.case_id=s.case_id and r.visitor_hash=s.visitor_hash
    and r.recovery_receipt_hash=s.receipt_hash
  where r.state='completed' and s.visitor_hash=p_visitor_hash
    and s.receipt_hash=p_receipt_hash and s.expires_at>clock_timestamp();
$$;

-- Bounded deletion operation only, NOT an installed scheduled cleanup.
create function public.purge_board_sense_recovery_reports(p_batch integer default 100)
returns integer
language plpgsql security invoker set search_path='' as $$
declare n integer;
begin
  if p_batch is null or p_batch not between 1 and 1000 then
    raise exception 'Invalid purge batch' using errcode='22023';
  end if;
  with expired as (
    select s.case_id from public.board_sense_recovery_reports s
      where s.expires_at<=clock_timestamp()
      order by s.expires_at,s.case_id limit p_batch
  )
  delete from public.board_sense_recovery_reports s
    using expired where s.case_id=expired.case_id;
  get diagnostics n = row_count;
  return n;
end; $$;

revoke all on function public.complete_board_sense_case_with_report(uuid,text,text,integer,text,bytea),
  public.read_board_sense_recovery_report(text,text),
  public.purge_board_sense_recovery_reports(integer) from public,anon,authenticated;
grant execute on function public.complete_board_sense_case_with_report(uuid,text,text,integer,text,bytea),
  public.read_board_sense_recovery_report(text,text),
  public.purge_board_sense_recovery_reports(integer) to service_role;
