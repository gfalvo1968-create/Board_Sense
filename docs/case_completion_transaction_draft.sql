-- REVIEW ONLY. Requires shared capacity accounting across all endpoints.
create function public.complete_board_sense_case(
    p_case_id uuid, p_visitor_hash text, p_photo_fingerprint text, p_limit integer
) returns boolean
language plpgsql security invoker set search_path = ''
as $$
declare
    reservation public.board_sense_case_reservations%rowtype;
    claimed boolean;
begin
    select * into reservation from public.board_sense_case_reservations
      where case_id = p_case_id and visitor_hash = p_visitor_hash
        and photo_fingerprint = p_photo_fingerprint for update;
    if not found then return false; end if;
    if reservation.state = 'completed' then return true; end if;
    if reservation.state not in ('processing','confirmation_processing')
       or reservation.expires_at <= clock_timestamp()
       or reservation.usage_date <> (now() at time zone 'UTC')::date
    then return false; end if;
    select c.allowed into claimed
      from public.claim_board_sense_free_use(p_visitor_hash,p_limit) c;
    if claimed is distinct from true then return false; end if;
    update public.board_sense_case_reservations set state = 'completed'
      where case_id = p_case_id;
    return true;
end;
$$;
revoke all on function public.complete_board_sense_case(uuid,text,text,integer)
from public, anon, authenticated;
grant execute on function public.complete_board_sense_case(uuid,text,text,integer)
to service_role;
-- Server supplies configured limit; never accept client limit.
-- Completion is accounting acknowledgement, not permission to rerun analysis.
-- Must reconcile lock ordering with reservation creation and legacy claims
-- before application. No report delivery until successful completion.
