# Bounded photo correction — review proposal, not deployed

## Customer rule proposed for approval

One free board analysis per anonymous network per UTC day. If the initial case
halts solely because one or two photos have unknown PCB classification, and
at least two other distinct photos pass PCB screening, offer one correction
opportunity for that case. Keep all accepted views, replace every flagged view,
and preserve the original view count (3–6). Reordering is allowed. No
combined grade or economics is delivered by a screening hold. No correction
for mixed boards, explicit loose components, arbitrary identity conflicts,
or a second hold after correction. Invalid uploads and exact byte duplicates
remain governed by existing pre-claim checks.

This is a limited second attempt, not proof that a replacement photograph
shows the same physical board. All object and physical identity gates remain
mandatory. No free unlimited retries, no refunds to the daily board counter,
and no extension past the original UTC day. A retry consumes the one-time
correction slot before analysis; it cannot issue another slot.

## Server and ledger contract (future integration)

- Generate a cryptographically random opaque case receipt server-side; never
  accept a browser-generated entitlement or browser assertion of eligibility.
- Bind the entitlement to the original successful quota claim, server-derived
  visitor hash, UTC claim day, case ID and item_kind=auto. Derive keyed HMACs of
  validated original upload bytes using a separate server-only secret. Store
  only the receipt digest, view HMACs, flags, timestamps and entitlement state;
  no raw images, filenames, IP addresses or keys in the ledger or logs.
- Permit exactly one entitlement per original claim. Issue only following
  eligible server outcome. If issuance is unavailable, fail closed: no promise
  of a retry. Expire at the earlier of UTC day end or proposed 30 minutes
  after issuance. A new day must not redeem an old receipt.
- Retain browser-selected files in memory and send the receipt only to the
  exact API origin via a validated form field. Do not place it in a URL,
  analytics, durable browser storage or the handoff. Reload may require
  starting over. Do not accept altered retained files, new counts, or a
  receipt used by another visitor.
- Validate uploads and matching policy before consuming the receipt. In
  production use a private persistent database and a single conditional
  transactional claim with row locking/unique constraints, binding visitor,
  original claim and expiry. Exactly one concurrent redeemer succeeds. Do
  not use container-local storage, a client flag, a refund, or an in-memory
  lock as production authority. Explicitly deny anonymous and authenticated
  direct database access; only the backend service role may execute the
  narrowly scoped invoker RPC. Production database changes need separate
  review and authorization.
- Reserve the retry before recognition; a timeout or crash cannot issue a
  second retry. No automatic refunds. Keep daily board_count unchanged;
  record correction consumption separately. The normal quota check is
  bypassed only for an atomically redeemed, eligible correction receipt,
  never for arbitrary new requests.
- Expire and delete correction metadata on a short scheduled retention
  window, with independent verification of privacy and access control.

## Implementation status

The pure policy module and unit tests in this branch check retained-view
matching and a conservative eligibility allowlist. They do not grant,
persist, issue or redeem a receipt. No API integration, schema migration,
database access or deployment is included. Do not merge as a release fix.

Before enabling in production: verify actual schema/roles and RPC contract;
implement isolated staging ledger, atomic concurrent claim/replay tests,
day boundary, expiry, visitor mismatch, API failure, no retry-of-retry,
malformed and duplicate uploads, UI receipt lifecycle, and real non-tester
iPad tests with allowance before/after. Verify public single-photo flow,
case identity, and frontend/backend coordination separately. Confirm the
proposed one correction, two replacements and 30-minute maximum policy
with the owner. No claim that physical identity is proven by byte binding.

## Isolated ledger verification progress

Regression run 236 passed the initial pure policy and SQLite receipt lifecycle tests (227 passed, 9 skipped). The follow-up test harness adds a transactional original-claim table, foreign-key binding, one claim per visitor/UTC day, and tests that fabricated or ineligible claims cannot issue receipts. Redemption must leave the original daily count unchanged. These are synthetic test reservations only; the real quota RPC, application routes and Supabase database remain unchanged. Revalidate the follow-up commit before drawing conclusions. Owner approved the proposed one correction, two replacement views and 30-minute cap in conversation; production activation remains separate.
