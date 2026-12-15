# Temporary completed-report recovery — stage 1

**Review only.** This proposal is not enabled in the running API. The codec
and its synthetic tests are the first increment. Do not deploy until remaining
gates are green. Production and public sampling behavior remain unchanged.

## Approved intent

- A completed report may be recovered within 15 minutes of successful case
  completion without another allowance deduction or repeat image analysis.
- Recovery requires both the original visitor binding and a browser-held
  independent 256-bit random secret generated before upload. A lost response
  must not mean a lost receipt. Use a POST body, never a URL, and no-store
  response headers. Keep the secret in session-scoped browser storage, expire
  it, and never place it in analytics, diagnostics or application logs.
- Only audited customer-facing completed reports may be saved. No original
  uploads, raw image buffers or upload paths; remove unnecessary file names.
  Photo-derived inline blueprint previews are within the approved scope.
  Confirm all fields against actual payloads before enabling.
- The codec uses authenticated AES-256-GCM encryption with fresh nonces,
  binding the ciphertext to visitor, case UUID, and SHA-256 receipt digest.
  Persist only digest and ciphertext, not the raw receipt or key. Configure a
  separate server-side recovery key; fail closed if missing or invalid.
- The provisional serialized report ceiling is 16 MiB. Verify actual six-view
  report sizes and storage cost; reject oversized reports before accounting.
  Never truncate a valid report silently or deduct allowance for a failed save.

## Required database and API changes (not implemented yet)

1. Service-role-only recovery table and RPCs, with RLS and revoked anonymous
   and authenticated grants. Unique visitor/receipt digest and unique case ID.
   Store ciphertext, case ID, visitor hash, receipt digest and expiry only.
2. Acquire the shared visitor/day capacity lock before touching a case row,
   consistent with all existing reservation and completion paths. In one
   transaction verify eligible case/visitor/fingerprint, durably store the
   recovery ciphertext, and call the existing completion accounting operation.
   A failure must roll back both storage and the allowance deduction. A
   completed case cannot attach, replace or prolong a recovery copy. Do not
   allow duplicate receipts to charge another case.
3. Recover via generic bounded read-only POST operation for the exact
   visitor/receipt. Only return unexpired successfully completed ciphertext;
   decrypt with the original binding. No charge or expiry extension. Avoid
   user-facing distinction between invalid receipt, wrong visitor and expiry.
4. Configure a verified independent scheduled deletion mechanism; enforce
   expiry immediately on reads even if deletion is delayed. Check database
   backups/retention and key lifecycle. Fifteen minutes is an access limit,
   not yet a proven physical deletion guarantee. No claim of permanent erasure
   until retention and cleanup are verified.
5. Add server-side recovery request throttling, HTTPS/no-store controls,
   secret-log hygiene, explicit recovery flag off by default, fail-closed
   configuration, and a same-visitor client flow for lost responses. No
   automatic reanalysis or second allowance charge.
6. Validate isolated PostgreSQL concurrency, transaction rollback, eligibility,
   unique receipt reuse, role permissions, wrong visitor, expiry, cleanup,
   replay and day rollover; then live staging lost-response and six-view
   report retrieval tests. Check the returned report exactly matches the
   delivered report, including all six blueprint views. No production release
   without review of those results.

The credential/receipt format is deliberately strict; client entropy generation
still needs its own test. The codec does not perform authorization, time
validation, payload redaction, database storage or cleanup by itself.

## Stage 2 draft (isolated verification only)

The draft SQL file `case_report_recovery_transaction_draft.sql` adds the
transaction, receipt digest binding, read cutoff, and an explicit bounded
purge RPC. It uses the existing allowance ledger and an immutable recovery
table (no application UPDATE grant). Reservations with an unpurged report
cannot be deleted; preserve that parent across UTC midnight until the report
expires and is purged. The receipt digest remains on its reservation until
the ordinary reservation retention period ends; it is not a permanent
receipt blacklist. A fresh receipt is required for each new client case.

This file is tested using disposable PostgreSQL and synthetic data; it must not
be applied to a running database or called by the API before the staging
migration is reviewed. The purge RPC is not a scheduled task. Actual database
retention, scheduling, capacity, browser integration, rate limits and
end-to-end recovery remain separate gates.
