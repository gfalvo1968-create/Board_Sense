# Case reservation contract (proposed, not deployed)

Use a separate staging database first. Preserve the existing public daily usage RPC for other endpoints.

- A server-generated opaque case ID binds a validated photo fingerprint, visitor hash, UTC usage day and expiry.
- Reserve capacity atomically against completed usage plus active reservations, serialized per visitor/day. All competing analysis endpoints must participate in the same capacity accounting before this is enabled.
- Limit initial attempts separately from completed usage to prevent repeated abandoned or expired cases from providing unlimited compute.
- State transitions: processing -> awaiting_confirmation -> confirmation_processing -> completed or rejected. Only the server may transition state.
- Confirmation requires the same visitor and exact photo fingerprint, an explicit confirmation, an unexpired case, and an atomic conditional update from awaiting_confirmation. Never allow a client-supplied state or allowance limit.
- Finalize completed usage and reservation state in one transaction. Repeated finalization must not increment twice.
- Expiration or failure releases reserved capacity but not the separate attempt budget. Do not expose partial valuable reports as unlimited free attempts.
- No raw photographs, filenames, or IP addresses in reservation records. Restrict access to service role, enable RLS, and revoke public execution.
- Verify UTC rollover, concurrency, expiry, replay, altered photos, visitor mismatch, failure recovery, and coexistence with single-photo endpoints.
- The 15-minute confirmation window is provisional. Do not enable until staging integration and non-tester ledger tests pass.
