-- Disposable database only. Fixtures and artificial failure triggers roll back.
begin;
create function public.test_cleanup_failure() returns trigger language plpgsql set search_path='' as $$
begin
  if current_setting('srf.test_force_cleanup_failure',true)='yes' then
    raise exception 'Synthetic purge failure';
  end if;
  return old;
end; $$;
create trigger test_cleanup_failure before delete on public.board_sense_recovery_reports
  for each row execute function public.test_cleanup_failure();
create function public.test_cleanup_age_on_charge() returns trigger language plpgsql set search_path='' as $$
begin
  if current_setting('srf.test_age_heartbeat_on_charge',true)='yes' then
    update public.board_sense_recovery_cleanup_health
      set last_success=clock_timestamp()-interval '3 minutes' where singleton;
  end if;
  return new;
end; $$;
create trigger test_cleanup_age_on_charge after insert or update on public.board_sense_public_daily_usage
  for each row execute function public.test_cleanup_age_on_charge();

set local role service_role;
do $test$
declare
 v text:=md5(gen_random_uuid()::text); w text:=md5(gen_random_uuid()::text);
 f text:=repeat('a',64); h text:=repeat('b',64); h2 text:=repeat('c',64);
 p bytea:=decode('53524631'||repeat('a1',28),'hex');
 c uuid; c2 uuid; backlog uuid; last_good timestamptz; old_time timestamptz;
begin
 if public.board_sense_recovery_ready() then raise exception 'missing heartbeat accepted'; end if;
 c:=public.reserve_board_sense_case(v,f,2,3);
 if c is null then raise exception 'reserve failed'; end if;
 if public.complete_board_sense_case_with_report(c,v,f,2,h,p) then raise exception 'unhealthy completion charged'; end if;
 if exists(select 1 from public.board_sense_public_daily_usage where visitor_hash=v)
   or exists(select 1 from public.board_sense_recovery_reports where case_id=c)
   or (select state from public.board_sense_case_reservations where case_id=c)<>'processing'
 then raise exception 'missing heartbeat altered case or allowance'; end if;
 if public.run_board_sense_recovery_cleanup()<>0 or not public.board_sense_recovery_ready()
 then raise exception 'successful cleanup should establish readiness'; end if;
 if not public.complete_board_sense_case_with_report(c,v,f,2,h,p) then raise exception 'healthy completion failed'; end if;
 c2:=public.reserve_board_sense_case(v,f,2,3);
 if c2 is null then raise exception 'second reservation failed'; end if;
 update public.board_sense_recovery_cleanup_health set last_success=clock_timestamp()-interval '3 minutes' where singleton;
 if public.board_sense_recovery_ready() then raise exception 'stale heartbeat accepted'; end if;
 if public.complete_board_sense_case_with_report(c2,v,f,2,h2,p) then raise exception 'stale heartbeat allowed completion'; end if;
 if (select board_count from public.board_sense_public_daily_usage where visitor_hash=v)<>1
   or (select state from public.board_sense_case_reservations where case_id=c2)<>'processing'
   or exists(select 1 from public.board_sense_recovery_reports where case_id=c2)
 then raise exception 'stale heartbeat altered usage, case or report'; end if;
 if not exists(select 1 from public.read_board_sense_recovery_report(v,h)) then
   raise exception 'cleanup outage blocked valid prior report'; end if;
 update public.board_sense_recovery_cleanup_health set last_success=clock_timestamp()+interval '3 minutes' where singleton;
 if public.board_sense_recovery_ready() then raise exception 'future heartbeat accepted'; end if;
 perform public.run_board_sense_recovery_cleanup();
 if not public.board_sense_recovery_ready() then raise exception 'fresh run not accepted'; end if;

 -- A cleanup outage that appears after the accounting operation must roll back.
 perform set_config('srf.test_age_heartbeat_on_charge','yes',true);
 begin
   perform public.complete_board_sense_case_with_report(c2,v,f,2,h2,p);
   raise exception 'post-charge health change not exercised' using errcode='P0002';
 exception when sqlstate 'P0001' then
   if sqlerrm<>'Recovery cleanup unavailable' then raise; end if;
 end;
 perform set_config('srf.test_age_heartbeat_on_charge','no',true);
 if (select board_count from public.board_sense_public_daily_usage where visitor_hash=v)<>1
   or (select state from public.board_sense_case_reservations where case_id=c2)<>'processing'
   or exists(select 1 from public.board_sense_recovery_reports where case_id=c2)
   or not public.board_sense_recovery_ready()
 then raise exception 'post-charge rollback failed'; end if;

 -- Synthetic older-than-grace-period backlog. A fresh heartbeat alone is insufficient.
 backlog:=public.reserve_board_sense_case(w,f,1,3);
 if backlog is null or not public.complete_board_sense_case(backlog,w,f,1) then raise exception 'backlog fixture failed'; end if;
 old_time:=clock_timestamp()-interval '18 minutes';
 update public.board_sense_case_reservations set recovery_receipt_hash=h where case_id=backlog;
 insert into public.board_sense_recovery_reports(case_id,visitor_hash,receipt_hash,sealed_report,completed_at,expires_at)
 values(backlog,w,h,p,old_time,old_time+interval '15 minutes');
 if public.board_sense_recovery_ready() then raise exception 'old backlog accepted'; end if;
 if public.complete_board_sense_case_with_report(c2,v,f,2,h2,p) then raise exception 'backlog allowed charge'; end if;
 if exists(select 1 from public.read_board_sense_recovery_report(w,h)) then raise exception 'backlog report readable'; end if;
 select last_success into last_good from public.board_sense_recovery_cleanup_health where singleton;
 perform set_config('srf.test_force_cleanup_failure','yes',true);
 begin
   perform public.run_board_sense_recovery_cleanup();
   raise exception 'purge failure not exercised' using errcode='P0002';
 exception when sqlstate 'P0001' then
   if sqlerrm<>'Synthetic purge failure' then raise; end if;
 end;
 perform set_config('srf.test_force_cleanup_failure','no',true);
 if (select last_success from public.board_sense_recovery_cleanup_health where singleton) is distinct from last_good
    or public.board_sense_recovery_ready()
    or not exists(select 1 from public.board_sense_recovery_reports where case_id=backlog)
 then raise exception 'failed purge refreshed heartbeat or erased record'; end if;
 if public.run_board_sense_recovery_cleanup()<>1 or not public.board_sense_recovery_ready()
 then raise exception 'backlog cleanup did not restore readiness'; end if;
 if not public.complete_board_sense_case_with_report(c2,v,f,2,h2,p) then raise exception 'recovered service failed'; end if;
 if (select board_count from public.board_sense_public_daily_usage where visitor_hash=v)<>2
   or not exists(select 1 from public.read_board_sense_recovery_report(v,h2))
 then raise exception 'healthy recovery incorrectly charged or missing report'; end if;
 raise notice 'Cleanup health gate regression passed';
end; $test$;
rollback;

-- Disposable concurrency tests follow: establish a fresh heartbeat.
set role service_role;
select public.run_board_sense_recovery_cleanup();
reset role;
