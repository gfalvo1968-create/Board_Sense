-- Run ONLY on a disposable CI database, never a hosted project.
\set ON_ERROR_STOP on
create role anon nologin;
create role authenticated nologin;
create role service_role nologin bypassrls;
create table public.board_sense_public_daily_usage (
 usage_date date not null, visitor_hash text not null,
 board_count integer not null default 0 check (board_count>=0),
 referral_source text,country_code text,region_code text,city_name text,
 first_seen_at timestamptz not null default now(),
 last_seen_at timestamptz not null default now(),
 primary key(usage_date,visitor_hash)
);
alter table public.board_sense_public_daily_usage enable row level security;
grant select,insert,update on public.board_sense_public_daily_usage to service_role;
\ir ../../supabase/migrations/20261006160000_harden_existing_board_usage_claim.sql
\ir ../../docs/sql/bounded_photo_correction_candidate.sql

do $$
begin
 if has_function_privilege('anon','public.reserve_board_correction_case(text,uuid)','EXECUTE')
 or has_function_privilege('authenticated','public.issue_board_correction_receipt(uuid,text,text,text[],text[])','EXECUTE')
 or has_function_privilege('anon','public.redeem_board_correction_receipt(text,text,text[])','EXECUTE')
 or has_schema_privilege('anon','board_correction_private','USAGE')
 or has_table_privilege('authenticated','board_correction_private.reservations','SELECT')
 then raise exception 'Public correction permission leak'; end if;
end;
$$;

set role service_role;
do $$
declare
 v text := repeat('a',32);
 other text := repeat('b',32);
 claim uuid := '00000000-0000-4000-8000-000000000001';
 token text := repeat('f',64);
 retained text[] := array[repeat('1',64),repeat('2',64),repeat('3',64),repeat('4',64)];
 rejected text[] := array[repeat('5',64),repeat('6',64)];
 replacement text[] := retained || array[repeat('7',64),repeat('8',64)];
 result record;
 expiry timestamptz;
begin
 if public.issue_board_correction_receipt(claim,v,token,retained,rejected) is not null
 then raise exception 'Fabricated claim accepted'; end if;
 select * into result from public.reserve_board_correction_case(v,claim);
 if result.allowed is not true or result.used_today<>1 then raise exception 'Original claim failed'; end if;
 select * into result from public.reserve_board_correction_case(v,'00000000-0000-4000-8000-000000000002');
 if result.allowed is not false or result.used_today<>1 then raise exception 'Extra claim allowed'; end if;
 if public.issue_board_correction_receipt(claim,other,token,retained,rejected) is not null
 then raise exception 'Cross-visitor issuance'; end if;
 if public.issue_board_correction_receipt(claim,v,token,retained,array[retained[1]]) is not null
 then raise exception 'Duplicate digest accepted'; end if;
 expiry := public.issue_board_correction_receipt(claim,v,token,retained,rejected);
 if expiry is null or expiry>clock_timestamp()+interval '30 minutes'
 then raise exception 'Valid receipt or expiration incorrect'; end if;
 if public.issue_board_correction_receipt(claim,v,repeat('e',64),retained,rejected) is not null
 then raise exception 'Second receipt issued'; end if;
 if public.redeem_board_correction_receipt(other,token,replacement)
 or public.redeem_board_correction_receipt(v,token,retained||rejected)
 or public.redeem_board_correction_receipt(v,token,array[replacement[1],replacement[1],replacement[3],replacement[4],replacement[5],replacement[6]])
 then raise exception 'Invalid redemption accepted'; end if;
 if not public.redeem_board_correction_receipt(v,token,replacement)
 then raise exception 'Valid redemption denied'; end if;
 if public.redeem_board_correction_receipt(v,token,replacement)
 then raise exception 'Receipt replay accepted'; end if;
 if (select board_count from public.board_sense_public_daily_usage where visitor_hash=v)<>1
 then raise exception 'Correction changed daily allowance'; end if;
end;
$$;
reset role;

-- Synthetic previous-day claim and expired current-day receipt. Cleanup must
-- never delete the current-day one-use marker or the underlying usage rows.
insert into public.board_sense_public_daily_usage(usage_date,visitor_hash,board_count)
values ((clock_timestamp() at time zone 'UTC')::date-1,repeat('9',32),1);
insert into board_correction_private.reservations
  (claim_id,visitor_hash,usage_date,receipt_digest,retained,rejected,expires_at)
values ('00000000-0000-4000-8000-000000000009',repeat('9',32),
        (clock_timestamp() at time zone 'UTC')::date-1,repeat('9',64),
        array[repeat('1',64),repeat('2',64)],array[repeat('3',64)],
        clock_timestamp()-interval '1 day');
set role service_role;
do $$
declare
  v text := repeat('8',32);
  claim uuid := '00000000-0000-4000-8000-000000000008';
  token text := repeat('8',64);
  result record;
begin
  select * into result from public.reserve_board_correction_case(v,claim);
  if result.allowed is not true then raise exception 'Expiry fixture claim failed'; end if;
  if public.issue_board_correction_receipt(claim,v,token,array[repeat('1',64),repeat('2',64)],array[repeat('3',64)]) is null
    then raise exception 'Expiry fixture issuance failed'; end if;
  update board_correction_private.reservations set expires_at=clock_timestamp()-interval '1 second' where claim_id=claim;
  if public.redeem_board_correction_receipt(v,token,array[repeat('1',64),repeat('2',64),repeat('4',64)])
    then raise exception 'Expired receipt redeemed'; end if;
  if board_correction_private.purge_prior_day_reservations()<>1
    then raise exception 'Cleanup count incorrect'; end if;
  if board_correction_private.purge_prior_day_reservations()<>0
    then raise exception 'Cleanup removed current-day rows'; end if;
  if not exists(select 1 from board_correction_private.reservations where claim_id=claim)
    then raise exception 'Expired same-day receipt marker deleted'; end if;
  if public.issue_board_correction_receipt(claim,v,repeat('7',64),array[repeat('1',64),repeat('2',64)],array[repeat('3',64)]) is not null
    then raise exception 'Expiry allowed reissue'; end if;
  if (select board_count from public.board_sense_public_daily_usage where visitor_hash=repeat('9',32))<>1
    then raise exception 'Cleanup altered original daily ledger'; end if;
end;
$$;
reset role;
do $$
begin
  if has_function_privilege('anon','board_correction_private.purge_prior_day_reservations()','EXECUTE')
     or has_function_privilege('authenticated','board_correction_private.purge_prior_day_reservations()','EXECUTE')
  then raise exception 'Public cleanup privilege leak'; end if;
end;
$$;
