-- REVIEW ONLY: not applied. Requires shared quota transaction integration.
create table public.board_sense_case_reservations (
    case_id uuid primary key default gen_random_uuid(),
    visitor_hash text not null check (visitor_hash ~ '^[0-9a-f]{32}$'),
    photo_fingerprint text not null check (photo_fingerprint ~ '^[0-9a-f]{64}$'),
    usage_date date not null,
    created_at timestamptz not null default now(),
    expires_at timestamptz not null,
    state text not null default 'processing' check (state in
      ('processing','awaiting_confirmation','confirmation_processing','completed','rejected','expired')),
    check (expires_at > created_at),
    check (expires_at <= created_at + interval '15 minutes')
);
alter table public.board_sense_case_reservations enable row level security;
revoke all on public.board_sense_case_reservations from public, anon, authenticated;
grant select, insert, update, delete on public.board_sense_case_reservations to service_role;
create index board_sense_case_reservations_capacity_idx
on public.board_sense_case_reservations (visitor_hash, usage_date, state, expires_at);
-- No public policies. No customer-facing RPCs.
-- Before application: implement shared visitor/day locking, attempt budget,
-- conditional confirmation consumption and atomic completion accounting.
