-- Run in disposable PostgreSQL only. All fixtures are rolled back.
begin;
set local role service_role;
do $test$
declare
 v text:=md5(gen_random_uuid()::text); w text:=md5(gen_random_uuid()::text);
 f text:=repeat('a',64); h text:=repeat('b',64);
 c uuid; t timestamptz; a boolean; got uuid; sealed bytea; n integer; i integer;
 p bytea:=decode('53524631'||repeat('a1',28),'hex');
begin
 if extract(second from clock_timestamp())>55 then
   perform pg_sleep(60-extract(second from clock_timestamp())+0.1);
 end if;
 perform public.run_board_sense_recovery_cleanup();
 t:=date_trunc('minute',clock_timestamp());
 -- A single dummy completed report, not a real photo or user allowance.
 c:=public.reserve_board_sense_case(v,f,1,3);
 if c is null or not public.complete_board_sense_case_with_report(c,v,f,1,h,p)
 then raise exception 'Recovery fixture failed'; end if;
 select r.admitted,r.case_id,r.sealed_report into a,got,sealed
   from public.read_board_sense_recovery_report_limited(v,h) r;
 if a is distinct from true or got is distinct from c or sealed is distinct from p
 then raise exception 'First read missing report'; end if;
 -- Valid-format misses count against the same visitor limit.
 for i in 1..4 loop
   select r.admitted,r.case_id,r.sealed_report into a,got,sealed
     from public.read_board_sense_recovery_report_limited(v,repeat('c',64)) r;
   if a is distinct from true or got is not null or sealed is not null
   then raise exception 'Miss leaked data or not admitted'; end if;
 end loop;
 select r.admitted,r.case_id,r.sealed_report into a,got,sealed
   from public.read_board_sense_recovery_report_limited(v,h) r;
 if date_trunc('minute',clock_timestamp())<>t then raise exception 'Test crossed minute boundary; retry test'; end if;
 if a is distinct from false or got is not null or sealed is not null
 then raise exception 'Sixth visitor request admitted or leaked report'; end if;
 if (select board_count from public.board_sense_public_daily_usage where visitor_hash=v)<>1
 then raise exception 'Recovery lookup changed analysis allowance'; end if;
 select r.admitted,r.case_id,r.sealed_report into a,got,sealed
   from public.read_board_sense_recovery_report_limited(w,h) r;
 if a is distinct from true or got is not null or sealed is not null
 then raise exception 'Other visitor read report'; end if;
 if exists(select 1 from public.board_sense_public_daily_usage where visitor_hash=w)
 then raise exception 'Lookup created allowance row'; end if;
 for i in 1..24 loop
   if public.claim_board_sense_recovery_request(md5(gen_random_uuid()::text)) is distinct from true
   then raise exception 'Global capacity denied early'; end if;
 end loop;
 if (select request_count from public.board_sense_recovery_request_windows where window_start=t and bucket='global')<>30
 then raise exception 'Incorrect global count'; end if;
 if public.claim_board_sense_recovery_request(md5(gen_random_uuid()::text))
 then raise exception 'Global cap bypassed'; end if;
 if public.claim_board_sense_recovery_request('invalid') then raise exception 'Invalid visitor accepted'; end if;
 -- Move the synthetic window to the distant past, not the database clock.
 update public.board_sense_recovery_request_windows set window_start=t-interval '16 minutes'
   where window_start=t;
 if public.claim_board_sense_recovery_request(v) is distinct from true
 then raise exception 'New minute did not restore capacity'; end if;
 if exists(select 1 from public.board_sense_recovery_request_windows where window_start=t-interval '16 minutes')
 then raise exception 'Opportunistic retention purge failed'; end if;
 if (select request_count from public.board_sense_recovery_request_windows where window_start=date_trunc('minute',clock_timestamp()) and bucket=v)<>1
 then raise exception 'New minute count incorrect'; end if;
 insert into public.board_sense_recovery_request_windows(window_start,bucket,request_count)
 values(t-interval '20 minutes',w,1);
 perform public.run_board_sense_recovery_cleanup();
 if exists(select 1 from public.board_sense_recovery_request_windows where window_start=t-interval '20 minutes')
 then raise exception 'Scheduled cleanup did not remove old counters'; end if;
 if not exists(select 1 from public.board_sense_recovery_request_windows where bucket=v)
 then raise exception 'Cleanup deleted live rate counter'; end if;
 if not exists(select 1 from public.read_board_sense_recovery_report(v,h)) then raise exception 'Rate limit altered report'; end if;
 if (select board_count from public.board_sense_public_daily_usage where visitor_hash=v)<>1
 then raise exception 'Rate limit altered allowance'; end if;
 raise notice 'Recovery request rate limit regression passed';
end; $test$;
rollback;
