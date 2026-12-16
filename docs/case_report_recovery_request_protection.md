# Protected recovery requests — release candidate

The recovery-only POST route is registered but the recovery feature flag remains
off, and the public analysis route still does not store reports.

- Strict JSON body containing only one 64-character lowercase hexadecimal
  receipt. 256-byte declared/streaming body limit; no query parameters.
  Invalid requests return generic errors without echoing receipt values.
- Both the configured origin check and no-store response middleware cover
  recovery. GET is not accepted. Application clients must never place a
  receipt in a URL; infrastructure log configuration still needs verification.
- The bridge uses only the shared limited-read RPC; denied lookup returns
  generic 429 with Retry-After 60. No legacy read fallback, analysis call,
  allowance claim or cleanup-health preflight on recovery reads.
- Provisional fixed UTC-minute limits: five admitted lookups per salted
  visitor hash, thirty total across all visitors. Both counters are updated
  in one transaction under a shared advisory lock. A valid-format wrong
  receipt is counted before lookup. Malformed request bodies are rejected
  before database work. Counters contain only bucket, minute and count;
  no receipts or report bytes. Expired counters are removed after 15 minutes
  by the scheduled worker and opportunistically during admitted lookups.
- Fixed windows allow a boundary burst and the global cap can temporarily
  deny legitimate visitors during a distributed attack. These are initial
  conservative ceilings; tune with real load tests and upstream proxy/DDoS
  rate limiting. Do not represent this as complete denial-of-service defense.
- A rollback test and separate multi-session test cover per-visitor and
  global caps, miss admission, unchanged allowance counts, expiry and worker
  cleanup. Actual staging HTTP gateway and browser receipt flow still need
  verification. Keep the feature flag off until the analysis write path
  and actual six-photo report checks are green.

## Verified staging update — Dec 15, 2026 (Eastern)

Both CI workflows passed, including 43 local recovery tests and 45 concurrent
rate-limit requests in disposable PostgreSQL. Installed the verified rate-limit
SQL draft only on SPIKE Correction Staging. Confirmed RLS on, no anonymous or
authenticated table/RPC access, and service-role-only lookup. A rollback-only
staging test admitted five per visitor and thirty globally, then denied extra
requests without creating a daily allowance row. The existing one-minute
scheduler removed a synthetic expired counter at 01:48 UTC Dec 16; readiness
remained true, zero counters and zero recovery reports remained. The actual
HTTP route is not yet deployed; customer storage and production unchanged.
