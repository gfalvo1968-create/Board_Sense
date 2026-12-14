-- Run only in isolated staging inside a rollback transaction after loading
-- schema, capacity, confirmation and shared claim drafts in that order.
do $test$
declare v text := md5(gen_random_uuid()::text); f text := repeat('a',64); c uuid; n integer; ok boolean;
begin
 c := public.reserve_board_sense_case(v,f,1,3);
 if c is null then raise exception 'reservation failed'; end if;
 if public.reserve_board_sense_case(v,f,1,3) is not null then raise exception 'second reservation allowed'; end if;
 select allowed into ok from public.claim_board_sense_free_use(v,1);
 if ok is distinct from false then raise exception 'legacy claim allowed'; end if;
 update public.board_sense_case_reservations set state='awaiting_confirmation' where case_id=c;
 if public.begin_board_sense_case_confirmation(c,v,repeat('b',64)) then raise exception 'altered photo accepted'; end if;
 if not public.begin_board_sense_case_confirmation(c,v,f) then raise exception 'confirmation failed'; end if;
 if public.begin_board_sense_case_confirmation(c,v,f) then raise exception 'replay accepted'; end if;
 if not public.complete_board_sense_case(c,v,f,1) then raise exception 'completion failed'; end if;
 if not public.complete_board_sense_case(c,v,f,1) then raise exception 'idempotent acknowledgement failed'; end if;
 select board_count into n from public.board_sense_public_daily_usage where visitor_hash=v;
 if n is distinct from 1 then raise exception 'incorrect count %',n; end if;
end $test$;
do $test$
declare v text := md5(gen_random_uuid()::text); f text := repeat('a',64); c uuid; c2 uuid; n integer;
begin
 c := public.reserve_board_sense_case(v,f,1,2);
 if c is null then raise exception 'initial reserve failed'; end if;
 update public.board_sense_case_reservations set state='awaiting_confirmation',created_at=now()-interval '16 minutes',expires_at=now()-interval '1 minute' where case_id=c;
 if public.begin_board_sense_case_confirmation(c,v,f) then raise exception 'expired confirmation accepted'; end if;
 if public.complete_board_sense_case(c,v,f,1) then raise exception 'expired completion accepted'; end if;
 c2 := public.reserve_board_sense_case(v,f,1,2);
 if c2 is null then raise exception 'expired capacity not released'; end if;
 update public.board_sense_case_reservations set state='awaiting_confirmation' where case_id=c2;
 if public.begin_board_sense_case_confirmation(c2,md5('other visitor'),f) then raise exception 'wrong visitor accepted'; end if;
 update public.board_sense_case_reservations set state='rejected' where case_id=c2;
 if public.reserve_board_sense_case(v,f,1,2) is not null then raise exception 'attempt budget bypassed'; end if;
 select coalesce(max(board_count),0) into n from public.board_sense_public_daily_usage where visitor_hash=v;
 if n<>0 then raise exception 'abandoned cases charged'; end if;
end $test$;
select 'all reservation regression assertions passed' as result;
