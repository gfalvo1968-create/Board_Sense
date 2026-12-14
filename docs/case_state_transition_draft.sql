-- Review only: server-controlled state transitions.
create function public.transition_board_sense_case(p_case_id uuid,p_visitor_hash text,p_photo_fingerprint text,p_target text)
returns boolean language plpgsql security invoker set search_path='' as $$
begin
 update public.board_sense_case_reservations
 set state=p_target
 where case_id=p_case_id and visitor_hash=p_visitor_hash and photo_fingerprint=p_photo_fingerprint
 and usage_date=(clock_timestamp() at time zone 'UTC')::date and expires_at>clock_timestamp()
 and ((p_target='awaiting_confirmation' and state='processing')
 or (p_target='rejected' and state in ('processing','awaiting_confirmation','confirmation_processing')));
 return found;
end; $$;
revoke all on function public.transition_board_sense_case(uuid,text,text,text) from public,anon,authenticated;
grant execute on function public.transition_board_sense_case(uuid,text,text,text) to service_role;

-- Regression assertions (isolated rollback test only):
/*
do $test$
declare v text:=md5(gen_random_uuid()::text); f text:=repeat('a',64); c uuid;
begin
 c:=public.reserve_board_sense_case(v,f,1,3);
 if c is null then raise exception 'reserve failed'; end if;
 if public.transition_board_sense_case(c,v,f,'completed') then raise exception 'illegal completion'; end if;
 if public.transition_board_sense_case(c,v,repeat('b',64),'awaiting_confirmation') then raise exception 'wrong fingerprint'; end if;
 if not public.transition_board_sense_case(c,v,f,'awaiting_confirmation') then raise exception 'pause failed'; end if;
 if not public.begin_board_sense_case_confirmation(c,v,f) then raise exception 'confirmation failed'; end if;
 if public.transition_board_sense_case(c,v,f,'awaiting_confirmation') then raise exception 'second pause allowed'; end if;
 if not public.transition_board_sense_case(c,v,f,'rejected') then raise exception 'reject failed'; end if;
 if public.complete_board_sense_case(c,v,f,1) then raise exception 'rejected completion'; end if;
end $test$;
select 'transition assertions passed' as result;
*/
