-- Disposable database only. All fixtures and the simulated failure trigger
-- roll back. Contents are synthetic bytes, never real reports or secrets.
begin;
create function public.test_report_write_failure() returns trigger
language plpgsql set search_path='' as $$
begin
  if new.receipt_hash=repeat('e',64) then
    raise exception 'Synthetic storage failure' using errcode='P0001';
  end if;
  return new;
end; $$;
create trigger test_report_write_failure before insert on public.board_sense_recovery_reports
  for each row execute function public.test_report_write_failure();

set local role service_role;
do $tests$
declare
 v text:=md5(gen_random_uuid()::text); other_v text:=md5(gen_random_uuid()::text);
 f text:=repeat('a',64); h text:=repeat('b',64);
 c uuid; c2 uuid; c3 uuid; c4 uuid; c5 uuid; c6 uuid; old_case uuid;
 payload bytea:=decode('53524631'||repeat('a1',28),'hex');
 other_payload bytea:=decode('53524631'||repeat('a2',28),'hex');
 actual bytea; n integer; t timestamptz;
begin
 c:=public.reserve_board_sense_case(v,f,3,10);
 if c is null then raise exception 'reserve failed'; end if;
 if exists (select 1 from public.read_board_sense_recovery_report(v,h)) then raise exception 'reserved case leaked'; end if;
 if public.complete_board_sense_case_with_report(c,other_v,f,3,h,payload) then raise exception 'wrong visitor completed'; end if;
 if public.complete_board_sense_case_with_report(c,v,repeat('c',64),3,h,payload) then raise exception 'wrong photos completed'; end if;
 if public.complete_board_sense_case_with_report(c,v,f,3,'invalid',payload) then raise exception 'invalid digest accepted'; end if;
 if public.complete_board_sense_case_with_report(c,v,f,3,h,decode('00','hex')) then raise exception 'malformed report accepted'; end if;
 if public.complete_board_sense_case_with_report(c,v,f,3,h,
   decode('53524631'||repeat('00',16777245),'hex')) then raise exception 'oversized report accepted'; end if;
 if public.complete_board_sense_case_with_report(c,v,f,3,h,null) then raise exception 'null payload accepted'; end if;
 if not public.complete_board_sense_case_with_report(c,v,f,3,h,payload) then raise exception 'completion failed'; end if;
 select board_count into n from public.board_sense_public_daily_usage where visitor_hash=v;
 if n is distinct from 1 then raise exception 'incorrect first deduction'; end if;
 select expires_at into t from public.board_sense_recovery_reports where case_id=c;
 if t is null or t<=clock_timestamp()+interval '14 minutes' or t>clock_timestamp()+interval '15 minutes' then
   raise exception 'invalid recovery lifetime';
 end if;
 select sealed_report into actual from public.read_board_sense_recovery_report(v,h);
 if actual is distinct from payload then raise exception 'recovered ciphertext differed'; end if;
 if exists (select 1 from public.read_board_sense_recovery_report(other_v,h)) then raise exception 'wrong visitor read'; end if;
 if exists (select 1 from public.read_board_sense_recovery_report(v,repeat('c',64))) then raise exception 'wrong receipt read'; end if;
 if public.complete_board_sense_case_with_report(c,v,f,3,h,other_payload) then raise exception 'replacement accepted'; end if;
 if public.complete_board_sense_case_with_report(c,v,f,3,repeat('c',64),other_payload) then raise exception 'second receipt accepted'; end if;
 if (select sealed_report from public.read_board_sense_recovery_report(v,h)) is distinct from payload
   or (select expires_at from public.board_sense_recovery_reports where case_id=c) is distinct from t
 then raise exception 'report or expiry changed'; end if;
 select board_count into n from public.board_sense_public_daily_usage where visitor_hash=v;
 if n is distinct from 1 then raise exception 'recovery/replay charged'; end if;
 c2:=public.reserve_board_sense_case(v,f,3,10);
 if c2 is null then raise exception 'second reserve failed'; end if;
 if public.complete_board_sense_case_with_report(c2,v,f,3,h,payload) then raise exception 'reused receipt accepted'; end if;
 if (select state from public.board_sense_case_reservations where case_id=c2)<>'processing'
   or (select board_count from public.board_sense_public_daily_usage where visitor_hash=v)<>1
 then raise exception 'receipt reuse altered usage or case'; end if;
 begin
   perform public.complete_board_sense_case_with_report(c2,v,f,3,repeat('e',64),payload);
   raise exception 'Storage failure not actually exercised' using errcode='P0002';
 exception when sqlstate 'P0001' then
   if sqlerrm<>'Synthetic storage failure' then raise; end if;
 end;
 if (select board_count from public.board_sense_public_daily_usage where visitor_hash=v)<>1
   or (select state from public.board_sense_case_reservations where case_id=c2)<>'processing'
   or (select recovery_receipt_hash from public.board_sense_case_reservations where case_id=c2) is not null
   or exists(select 1 from public.board_sense_recovery_reports where case_id=c2)
 then raise exception 'storage failure failed to roll back'; end if;
 if not public.transition_board_sense_case(c2,v,f,'awaiting_confirmation') then raise exception 'pause failed'; end if;
 if public.complete_board_sense_case_with_report(c2,v,f,3,repeat('c',64),payload) then raise exception 'unconfirmed case charged'; end if;
 if not public.begin_board_sense_case_confirmation(c2,v,f) then raise exception 'confirmation failed'; end if;
 if not public.complete_board_sense_case_with_report(c2,v,f,3,repeat('c',64),payload) then raise exception 'confirmed case failed'; end if;
 c3:=public.reserve_board_sense_case(v,f,3,10);
 if c3 is null then raise exception 'legacy reserve failed'; end if;
 if not public.complete_board_sense_case(c3,v,f,3) then raise exception 'legacy completion failed'; end if;
 if public.complete_board_sense_case_with_report(c3,v,f,3,repeat('d',64),payload) then raise exception 'legacy completed case accepted report'; end if;
 if (select board_count from public.board_sense_public_daily_usage where visitor_hash=v)<>3 then raise exception 'incorrect total'; end if;

 -- Old reservation day and expired/rejected states never charge.
 c4:=public.reserve_board_sense_case(other_v,f,3,10);
 update public.board_sense_case_reservations
   set usage_date=(now() at time zone 'UTC')::date-1 where case_id=c4;
 if public.complete_board_sense_case_with_report(c4,other_v,f,3,h,payload) then raise exception 'old day completed'; end if;
 c5:=public.reserve_board_sense_case(other_v,f,3,10);
 update public.board_sense_case_reservations
   set created_at=now()-interval '16 minutes',expires_at=now()-interval '1 minute' where case_id=c5;
 if public.complete_board_sense_case_with_report(c5,other_v,f,3,h,payload) then raise exception 'expired case completed'; end if;
 c6:=public.reserve_board_sense_case(other_v,f,3,10);
 if not public.transition_board_sense_case(c6,other_v,f,'rejected') then raise exception 'rejection fixture failed'; end if;
 if public.complete_board_sense_case_with_report(c6,other_v,f,3,h,payload) then raise exception 'rejected case completed'; end if;
 if exists(select 1 from public.board_sense_public_daily_usage where visitor_hash=other_v) then raise exception 'invalid cases charged'; end if;

 -- Insert a fully expired synthetic report to test read cutoff and purge.
 old_case:=public.reserve_board_sense_case(other_v,f,3,10);
 if old_case is null then raise exception 'expired report reserve failed'; end if;
 if not public.complete_board_sense_case(old_case,other_v,f,3) then raise exception 'expired report fixture failed'; end if;
 update public.board_sense_case_reservations set recovery_receipt_hash=h where case_id=old_case;
 t:=clock_timestamp()-interval '16 minutes';
 insert into public.board_sense_recovery_reports(case_id,visitor_hash,receipt_hash,sealed_report,completed_at,expires_at)
 values(old_case,other_v,h,payload,t,t+interval '15 minutes');
 if exists(select 1 from public.read_board_sense_recovery_report(other_v,h)) then raise exception 'expired report returned'; end if;
 if public.purge_board_sense_recovery_reports(1)<>1 then raise exception 'expired report not removed'; end if;
 if exists(select 1 from public.board_sense_recovery_reports where case_id=old_case)
   or not exists(select 1 from public.read_board_sense_recovery_report(v,h))
 then raise exception 'purge removed live report or left expired report'; end if;
 c4:=public.reserve_board_sense_case(other_v,f,3,10);
 if c4 is null then raise exception 'post-purge reserve failed'; end if;
 if public.complete_board_sense_case_with_report(c4,other_v,f,3,h,payload) then raise exception 'purged receipt reused'; end if;
 if (select board_count from public.board_sense_public_daily_usage where visitor_hash=other_v)<>1 then raise exception 'purged receipt charged'; end if;
 if public.purge_board_sense_recovery_reports(1)<>0 then raise exception 'purge was not idempotent'; end if;
 raise notice 'Recovery transaction regression assertions passed';
end; $tests$;
rollback;
