-- REVIEW ONLY: not a migration. Do not execute against the live project.
-- Prerequisite: existing public.board_sense_public_daily_usage and
-- public.claim_board_sense_free_use(text,integer,text,text,text,text).
-- The service role is the trusted server; application eligibility remains
-- mandatory. No browser may call these RPCs directly.
begin;
create schema board_correction_private;
revoke all on schema board_correction_private from public, anon, authenticated;
grant usage on schema board_correction_private to service_role;

create table board_correction_private.reservations (
  claim_id uuid primary key,
  visitor_hash text not null check (visitor_hash ~ '^[0-9a-f]{32}$'),
  usage_date date not null,
  reserved_at timestamptz not null default clock_timestamp(),
  receipt_digest text unique check (receipt_digest ~ '^[0-9a-f]{64}$'),
  retained text[],
  rejected text[],
  expires_at timestamptz,
  consumed_at timestamptz,
  unique (visitor_hash, usage_date),
  foreign key (usage_date, visitor_hash)
    references public.board_sense_public_daily_usage (usage_date, visitor_hash)
    on delete cascade,
  check ((receipt_digest is null and retained is null and rejected is null
           and expires_at is null and consumed_at is null)
      or (receipt_digest is not null and retained is not null and rejected is not null
           and expires_at is not null and cardinality(retained) between 2 and 5
           and cardinality(rejected) between 1 and 2
           and cardinality(retained)+cardinality(rejected) between 3 and 6))
);
alter table board_correction_private.reservations enable row level security;
revoke all on table board_correction_private.reservations from public, anon, authenticated;
grant select, insert, update on table board_correction_private.reservations to service_role;

-- New opt-in original-case entrypoint. It calls the existing atomic daily
-- claim with limit ONE and creates a reservation in the SAME transaction.
-- Legacy routes still use the original RPC and cannot manufacture a receipt.
create function public.reserve_board_correction_case(p_visitor_hash text, p_claim_id uuid)
returns table(allowed boolean, used_today integer, claim_day date)
language plpgsql security invoker set search_path = '' as $$
declare
  v_day date := (now() at time zone 'UTC')::date;
  v_allowed boolean;
  v_used integer;
begin
  if p_claim_id is null then raise exception 'Invalid case claim' using errcode='22023'; end if;
  select c.allowed, c.used_today into strict v_allowed, v_used
    from public.claim_board_sense_free_use(p_visitor_hash,1) c;
  if v_allowed then
    insert into board_correction_private.reservations(claim_id,visitor_hash,usage_date)
      values(p_claim_id,p_visitor_hash,v_day);
  end if;
  return query select v_allowed,v_used,v_day;
end;
$$;

-- Inputs are HMACs and a digest of a random server-issued receipt, not raw
-- images, filenames or tokens. Only a trusted eligible server outcome may
-- call issue. This SQL independently validates bounds and distinct digests.
create function public.issue_board_correction_receipt(
  p_claim_id uuid, p_visitor_hash text, p_receipt_digest text,
  p_retained text[], p_rejected text[])
returns timestamptz
language plpgsql security invoker set search_path = '' as $$
declare
  v_now timestamptz := clock_timestamp();
  v_day date := (v_now at time zone 'UTC')::date;
  v_expiry timestamptz;
begin
  if p_receipt_digest is null or p_receipt_digest !~ '^[0-9a-f]{64}$'
     or p_retained is null or p_rejected is null
     or array_ndims(p_retained) is distinct from 1
     or array_ndims(p_rejected) is distinct from 1
     or cardinality(p_retained) not between 2 and 5
     or cardinality(p_rejected) not between 1 and 2
     or cardinality(p_retained)+cardinality(p_rejected) not between 3 and 6
     or exists(select 1 from unnest(p_retained || p_rejected) as d(value)
               where d.value is null or d.value !~ '^[0-9a-f]{64}$')
     or (select count(distinct d.value) from unnest(p_retained || p_rejected) as d(value))
          <> cardinality(p_retained)+cardinality(p_rejected)
  then return null; end if;
  update board_correction_private.reservations r
     set receipt_digest=p_receipt_digest, retained=p_retained, rejected=p_rejected,
         expires_at=least(v_now + interval '30 minutes',
                         ((v_day+1)::timestamp at time zone 'UTC'))
   where r.claim_id=p_claim_id and r.visitor_hash=p_visitor_hash
     and r.usage_date=v_day and r.receipt_digest is null
  returning r.expires_at into v_expiry;
  return v_expiry;
end;
$$;

create function public.redeem_board_correction_receipt(
  p_visitor_hash text,p_receipt_digest text,p_submitted text[])
returns boolean
language plpgsql security invoker set search_path = '' as $$
declare
  v_now timestamptz := clock_timestamp();
  v_day date := (v_now at time zone 'UTC')::date;
  v_redeemed uuid;
begin
  if p_receipt_digest is null or p_receipt_digest !~ '^[0-9a-f]{64}$'
     or p_submitted is null or array_ndims(p_submitted) is distinct from 1
     or cardinality(p_submitted) not between 3 and 6
     or exists(select 1 from unnest(p_submitted) as d(value)
               where d.value is null or d.value !~ '^[0-9a-f]{64}$')
     or (select count(distinct d.value) from unnest(p_submitted) as d(value))
          <> cardinality(p_submitted)
  then return false; end if;
  -- UPDATE takes a row lock and rechecks predicates after concurrent writes.
  -- No quota counter is decremented or incremented during redemption.
  update board_correction_private.reservations r set consumed_at=v_now
   where r.receipt_digest=p_receipt_digest and r.visitor_hash=p_visitor_hash
     and r.usage_date=v_day and r.expires_at>clock_timestamp()
     and r.consumed_at is null
     and cardinality(p_submitted)=cardinality(r.retained)+cardinality(r.rejected)
     and p_submitted @> r.retained and not (p_submitted && r.rejected)
  returning r.claim_id into v_redeemed;
  return v_redeemed is not null;
end;
$$;

revoke all on function public.reserve_board_correction_case(text,uuid) from public, anon, authenticated;
revoke all on function public.issue_board_correction_receipt(uuid,text,text,text[],text[]) from public, anon, authenticated;
revoke all on function public.redeem_board_correction_receipt(text,text,text[]) from public, anon, authenticated;
grant execute on function public.reserve_board_correction_case(text,uuid) to service_role;
grant execute on function public.issue_board_correction_receipt(uuid,text,text,text[],text[]) to service_role;
grant execute on function public.redeem_board_correction_receipt(text,text,text[]) to service_role;
-- Retain same-day records even after expiry/consumption to preserve the
-- one-correction invariant. Only a backend maintenance job may purge prior
-- UTC days. Bounded batches avoid holding an unbounded number of row locks.
create index correction_reservations_day_idx
  on board_correction_private.reservations(usage_date);
grant delete on table board_correction_private.reservations to service_role;
create function board_correction_private.purge_prior_day_reservations()
returns integer
language plpgsql security invoker set search_path = '' as $$
declare
  removed integer;
begin
  delete from board_correction_private.reservations r
    where r.claim_id in (
      select old.claim_id from board_correction_private.reservations old
        where old.usage_date < (clock_timestamp() at time zone 'UTC')::date
        order by old.usage_date,old.claim_id
        limit 1000 for update skip locked
    );
  get diagnostics removed = row_count;
  return removed;
end;
$$;
revoke all on function board_correction_private.purge_prior_day_reservations()
  from public, anon, authenticated;
grant execute on function board_correction_private.purge_prior_day_reservations()
  to service_role;
commit;
-- Before migration: test actual Postgres transactions, roles, concurrent
-- requests, expiry, cleanup of private metadata (including consumed rows),
-- and server-only eligibility. No deployment or schema change authorized.
