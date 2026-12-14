-- REVIEW ONLY. All claim and completion paths must acquire this same lock
-- BEFORE touching reservation rows or daily usage. Do not enable independently.
create function public.lock_board_sense_capacity(p_visitor_hash text, p_day date)
returns void language sql security invoker set search_path = '' as $$
 select pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
   'board-sense-capacity:' || p_visitor_hash || ':' || (p_day - date '2000-01-01')::text, 0));
$$;
revoke all on function public.lock_board_sense_capacity(text,date) from public,anon,authenticated;
grant execute on function public.lock_board_sense_capacity(text,date) to service_role;

create function public.reserve_board_sense_case(p_visitor_hash text,p_photo_fingerprint text,p_limit integer,p_attempt_limit integer)
returns uuid language plpgsql security invoker set search_path = '' as $$
declare
 d date := (now() at time zone 'UTC')::date;
 used_count integer;
 active_count bigint;
 attempt_count bigint;
 new_id uuid;
begin
 if p_visitor_hash is null or p_visitor_hash !~ '^[0-9a-f]{32}$'
 or p_photo_fingerprint is null or p_photo_fingerprint !~ '^[0-9a-f]{64}$'
 or p_limit is null or p_limit not between 1 and 100
 or p_attempt_limit is null or p_attempt_limit not between p_limit and 300
 then raise exception 'Invalid reservation parameters' using errcode='22023'; end if;
 perform public.lock_board_sense_capacity(p_visitor_hash,d);
 select coalesce(max(board_count),0) into used_count
 from public.board_sense_public_daily_usage where visitor_hash=p_visitor_hash and usage_date=d;
 select count(*),count(*) filter(where state in ('processing','awaiting_confirmation','confirmation_processing') and expires_at>clock_timestamp())
 into attempt_count,active_count from public.board_sense_case_reservations
 where visitor_hash=p_visitor_hash and usage_date=d;
 if used_count+active_count>=p_limit or attempt_count>=p_attempt_limit then return null; end if;
 insert into public.board_sense_case_reservations(visitor_hash,photo_fingerprint,usage_date,created_at,expires_at)
 values(p_visitor_hash,p_photo_fingerprint,d,now(),now()+interval '15 minutes')
 returning case_id into new_id;
 return new_id;
end;
$$;
revoke all on function public.reserve_board_sense_case(text,text,integer,integer) from public,anon,authenticated;
grant execute on function public.reserve_board_sense_case(text,text,integer,integer) to service_role;
-- Retain attempt records through their UTC day. Server sets limits.
-- Existing claim RPC must be revised to count active reservations under the same lock.
-- Completion must acquire lock first and convert its own reservation without counting it twice.
-- Prior completion draft is superseded in lock ordering; reconcile before testing.
