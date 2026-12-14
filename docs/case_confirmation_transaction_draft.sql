-- REVIEW ONLY. Requires reservation schema and shared quota integration.
create function public.begin_board_sense_case_confirmation(
    p_case_id uuid, p_visitor_hash text, p_photo_fingerprint text
) returns boolean
language plpgsql security invoker set search_path = ''
as $$
declare changed uuid;
begin
    update public.board_sense_case_reservations
       set state = 'confirmation_processing'
     where case_id = p_case_id
       and visitor_hash = p_visitor_hash
       and photo_fingerprint = p_photo_fingerprint
       and state = 'awaiting_confirmation'
       and expires_at > clock_timestamp()
       and usage_date = (clock_timestamp() at time zone 'UTC')::date
     returning case_id into changed;
    return changed is not null;
end;
$$;
revoke all on function public.begin_board_sense_case_confirmation(uuid,text,text)
from public, anon, authenticated;
grant execute on function public.begin_board_sense_case_confirmation(uuid,text,text)
to service_role;
-- API must validate explicit operator confirmation before calling.
-- Concurrent callers contend on the same row; only one transition succeeds.
-- No allowance increment here; completion must be a separate atomic transaction.
