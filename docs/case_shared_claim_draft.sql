-- REVIEW ONLY. Supersedes case_completion_transaction_draft.sql.
-- Apply only with reservation schema and capacity functions in isolated staging.
create or replace function public.claim_board_sense_free_use(
 p_visitor_hash text,p_limit integer,p_referral_source text default null,
 p_country_code text default null,p_region_code text default null,p_city_name text default null
) returns table(allowed boolean,used_today integer)
language plpgsql security invoker set search_path='' as $$
declare d date := (now() at time zone 'UTC')::date;
 used_count integer; active_count bigint;
begin
 if p_visitor_hash is null or p_visitor_hash !~ '^[0-9a-f]{32}$'
 or p_limit is null or p_limit not between 1 and 100
 then raise exception 'Invalid usage claim' using errcode='22023'; end if;
 perform public.lock_board_sense_capacity(p_visitor_hash,d);
 select coalesce(max(u.board_count),0) into used_count
 from public.board_sense_public_daily_usage u where u.visitor_hash=p_visitor_hash and u.usage_date=d;
 select count(*) into active_count from public.board_sense_case_reservations r
 where r.visitor_hash=p_visitor_hash and r.usage_date=d
 and r.state in ('processing','awaiting_confirmation','confirmation_processing')
 and r.expires_at>clock_timestamp();
 if used_count+active_count>=p_limit then return query select false,used_count; return; end if;
 insert into public.board_sense_public_daily_usage as u
 (usage_date,visitor_hash,board_count,referral_source,country_code,region_code,city_name,first_seen_at,last_seen_at)
 values(d,p_visitor_hash,1,p_referral_source,p_country_code,p_region_code,p_city_name,now(),now())
 on conflict(usage_date,visitor_hash) do update set board_count=u.board_count+1,last_seen_at=now(),
 referral_source=coalesce(u.referral_source,excluded.referral_source),
 country_code=coalesce(u.country_code,excluded.country_code),
 region_code=coalesce(u.region_code,excluded.region_code),
 city_name=coalesce(u.city_name,excluded.city_name)
 where u.board_count<p_limit
 returning u.board_count into used_count;
 if not found then
   select coalesce(max(u.board_count),0) into used_count
   from public.board_sense_public_daily_usage u where u.visitor_hash=p_visitor_hash and u.usage_date=d;
   return query select false,used_count; return;
 end if;
 return query select true,used_count;
end; $$;
revoke all on function public.claim_board_sense_free_use(text,integer,text,text,text,text) from public,anon,authenticated;
grant execute on function public.claim_board_sense_free_use(text,integer,text,text,text,text) to service_role;

create function public.complete_board_sense_case(p_case_id uuid,p_visitor_hash text,p_photo_fingerprint text,p_limit integer)
returns boolean language plpgsql security invoker set search_path='' as $$
declare d date := (now() at time zone 'UTC')::date;
 r public.board_sense_case_reservations%rowtype; claimed boolean;
begin
 if p_visitor_hash is null or p_visitor_hash !~ '^[0-9a-f]{32}$'
 or p_limit is null or p_limit not between 1 and 100 then return false; end if;
 perform public.lock_board_sense_capacity(p_visitor_hash,d);
 select * into r from public.board_sense_case_reservations
 where case_id=p_case_id and visitor_hash=p_visitor_hash and photo_fingerprint=p_photo_fingerprint for update;
 if not found then return false; end if;
 if r.state='completed' then return true; end if;
 if r.usage_date<>d or r.expires_at<=clock_timestamp()
 or r.state not in ('processing','confirmation_processing') then return false; end if;
 -- Exclude this reservation from active capacity within the same transaction.
 update public.board_sense_case_reservations set state='completed' where case_id=p_case_id;
 select c.allowed into claimed from public.claim_board_sense_free_use(p_visitor_hash,p_limit) c;
 if claimed is distinct from true then
   update public.board_sense_case_reservations set state=r.state where case_id=p_case_id;
   return false;
 end if;
 return true;
end; $$;
revoke all on function public.complete_board_sense_case(uuid,text,text,integer) from public,anon,authenticated;
grant execute on function public.complete_board_sense_case(uuid,text,text,integer) to service_role;
-- Test transaction rollover, expiry during lock waits, privileges and concurrent legacy claims.
-- Do not deploy until API transitions, attempt budget, and isolated staging tests are complete.
