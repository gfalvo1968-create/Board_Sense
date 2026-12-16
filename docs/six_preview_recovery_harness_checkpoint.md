# Recovery-only checker repair — staging checkpoint

Date: 2026-12-15 Eastern (2026-12-16 UTC ledger). Scope: verifier and tests only. No application runtime, outline detector, production, quota or database schema changes; no new analysis request, no new case.

## Failure isolation

Previous corrected live analysis returned HTTP 200, private/no-store, six previews and independently recorded canonical report SHA-256:
`373d4a747aa3add6ca5e9b200e782e4c94a2d7efe34c9c59168c2c4d23f62258`.
The verifier then reassigned the HTTP client variable `c` to `b["coordinate_space"]` in a photo loop. The next `allowance()` called `c.get(...)` on a dictionary rather than the transport; it returned None and raised AttributeError on `raise_for_status()`. No follow-up POST /recover-case for that receipt occurred. This is a **test-harness failure**, distinct from the earlier, separately recorded post-commit HTTP 503 incident addressed in code commit `d4ab82d4c6541d5a7bb79b7f3ce05aae88c1c291`.

A staging metadata-only inspection at approximately 02:31 UTC confirmed state=completed, encrypted report size=1,574,765 bytes, completed 02:27:39.189187 UTC, expires 02:42:39.189187 UTC, recovery window open at inspection. The random browser-equivalent receipt had been generated in the failed Python process, never logged/persisted, and was lost on exit. Its hash is not an authentication credential. As a result, **a live exact recovery of that specific original report cannot be verified**. Do not attempt to bypass receipt/visitor binding, extract keys, extend expiry, reset ledger or spend another allowance. There is no proof of a live application recovery failure for that receipt either: the request did not occur.

## Corrected verifier

`scripts/verify_staging_report_recovery.py` is strictly staging-only and recovery-only. It accepts a retained original receipt through non-echoing input/stdin, plus an independently recorded original SHA-256 and original visitor identifier. It performs only GET /free-usage and two POST /recover-case calls, compares canonical report digest on each and verifies the exact Test 130 six-preview contract. The HTTP client is separate from photo-coordinate locals, and final allowance is checked even when a verification assertion fails. It will not generate a replacement receipt for a positive report recovery. It never uploads, writes a report, accesses an analysis endpoint, or changes limits. No secrets or full report bodies in console/Git. The old local analysis-driving script has been replaced in scratch by a shim to this recovery-only checker. For a future permitted run, keep the original receipt in memory until the recovery-only check completes; compare against independently recorded digest, not a digest established by recovery.

Examples (do not substitute a receipt hash or place a raw receipt on the command line):

- `python scripts/verify_staging_report_recovery.py --expected-sha256 ORIGINAL_SHA256 --expected-visitor ORIGINAL_VISITOR` (secure interactive receipt prompt).
- `python scripts/verify_staging_report_recovery.py --probe-only` (negative endpoint checks only, never positive recovery evidence).

## Verification evidence

- Existing backend suite 58/58 preserved; seven new verifier tests pass (65/65 combined). Tests include real in-process FastAPI recovery route with actual protected report codec, two exact reads, read-only limited RPC calls, no analysis/completion/ledger write; correct six-preview/marker evidence; unchanged usage; missing receipt; wrong original digest; wrong visitor; allowance change; invalid reference; HTTP 404/429/503 vs transport failure; deny analysis endpoint; distinguish negative probes from exact recovery.
- Independent local replay used six real Test 130 preview derivatives previously byte-for-byte matched against the live report. Real recovery route, real authenticated encryption and decryption, mocked read-only database RPC and simulated allowance snapshot. Two exact reads, 6/6 previews, marker counts [8,0,0,4,5,0], zero RPC writes, zero analysis, fixture allowance 2→2. Reconstructed local fixture canonical SHA-256 `84dccfeebce2ffb6da742165864b40566bf4260acfecfe958a10190e2d1a75f0`. **This is not the original live report digest.** No private photo, receipt, report or key committed.
- Live staging recovery-only negative probes: malformed receipt HTTP 400; randomly generated non-matching receipt HTTP 404; both no-store. Read-only live allowance before and after exactly used_today=2, limit=1, remaining=0, day_utc=2026-12-16, same visitor. No live analysis or allowance deduction. Normal staging limit already restored from the previous checkpoint; no temporary change was needed or made this time.
- Railway staging last successful code deployment `2963f0c5-8bb5-429b-9fe8-a2617964648f`, source commit `d4ab82d4c6541d5a7bb79b7f3ce05aae88c1c291`, unchanged. All code changes in this checkpoint are test/evidence only, no runtime redeployment required. Production untouched. PCB board-outline detector unchanged.

## Gate status

| Gate | Result |
|---|---|
| Test-script root cause and correction | PASS |
| 58 pre-existing backend regressions | PASS |
| 7 new script regressions | PASS |
| Local six-preview exact protected recovery (fixture) | PASS |
| Live rejection checks and allowance unchanged | PASS |
| Exact positive recovery of latest live report | NOT VERIFIED — original receipt lost at harness exit |
| Normal staging limit | CONFIRMED 1 |
| Production/outline detector | UNCHANGED |

Do not mark the final live positive recovery gate green based on local fixtures, negative probes, metadata or an encrypted row alone. A later explicitly authorized new staging case could exercise the corrected positive live check, but would not be recovery of the earlier report, and is outside this no-new-analysis task.
