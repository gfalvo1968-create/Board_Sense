# Report recovery server bridge — release-candidate increment

This is an inactive server-side connection, not a public endpoint. The existing
analysis route has not changed, and the staging service is not deployed from
this commit. Recovery must remain disabled until the remaining gates pass.

- RecoverySession uses only the server-derived visitor binding and hashes the
  browser receipt. A separately configured 32-byte encryption key and both
  reservation/recovery flags are required; neither flag is enabled by this
  change. No raw receipt/key in the storage RPC.
- The customer report candidate uses neutral photo labels instead of original
  upload filenames. Reject private upload fields, binary objects, unexpected
  embedded data or non-preview image URLs. Only JPEG blueprint derivatives
  at the six view/combined preview locations, bounded to 1200 pixels on the
  longest side and validated against the reported preview dimensions, are
  accepted. These previews are derived from the source image and may include
  background; they are not original uploaded files. No permanent raw upload
  storage is introduced. Full actual payload audit is still required.
- Seal before accounting. Send ciphertext as PostgreSQL bytea hex and pass
  only the configured server allowance. The lifecycle returns the sanitized
  report after atomic RPC success; a failed write has no fallback to legacy
  completion. Failed/ambiguous calls retain the existing lifecycle rejection
  attempt and timeout fallback. If the DB actually committed but the response
  was lost, the read-only recovery operation is the correct next action.
- read_internal verifies database response length and shape, authenticates
  ciphertext against the original visitor, receipt and case, and returns the
  saved report. It never invokes a claim/complete operation or the readiness
  gate; valid report reads survive a cleanup outage.

## Remaining before activation

1. Implement bounded, throttled public POST recovery endpoint; generic failure
   messages, no-store, origin checks, no receipt in URL/logs, strict small
   request limits. Verify real PostgREST bytea wire encoding and size.
2. Wire analyze-case preflight and atomic lifecycle completion exclusively for
   eligible public auto cases with the recovery feature flag enabled, preserving
   tester and unrelated paths. Audit filenames and actual full six-view
   payloads; no preview or report fields silently dropped.
3. Client generates receipt before upload, reuses it only on confirmation,
   preserves it after ambiguous response; never auto-resubmits or charges.
4. Staging end-to-end lost-response tests, throttling, expiry, concurrency,
   real six-photo report size and monitoring; approved key installation.
   No production release before verified.
