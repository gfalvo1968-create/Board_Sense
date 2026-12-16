# Approved fresh staging case — interrupted handoff evidence

Date: 2026-12-15 Eastern (UTC ledger 2026-12-16).
Scope: isolated Board Sense Launch Staging only; no production or outline-detector modifications.

## Observed facts

- Owner approved exactly one fresh completed case, temporarily allowing 3 uses against an existing count of 2, and restoring normal limit 1 without resetting the ledger.
- Preceding session raised the isolated staging limit and Railway deployment 55ef8e0f-a82f-4014-a381-6edb97e7f8f2 reached SUCCESS using runtime commit d4ab82d4c6541d5a7bb79b7f3ce05aae88c1c291.
- Railway HTTP telemetry for this staging service after 02:41 UTC records GET /free-usage HTTP 200 at 02:41:39.981, POST /analyze-case HTTP 200 at 02:42:22.534, GET /free-usage HTTP 200 at 02:42:25.917, and POST /analyze-case HTTP 200 at 02:43:07.084. This sequence is consistent with the one-case runner's initial identity request and bound confirmation; HTTP telemetry alone does not establish the response contents.
- On handoff the direct read-only /free-usage endpoint reported used_today=3, limit=3, remaining=0; the ledger increased by one relative to the previously verified baseline of 2. No further analysis request was submitted in this handoff.
- No POST /recover-case appeared in Railway HTTP telemetry for the fresh run window (02:41 through the final log inspection after restoration). The preceding runner's original independent report checksum, preview bytes and private receipt were not available to this continuation. Do not substitute the earlier report checksum or a newly generated receipt. Cannot establish the precise preceding process interruption cause or claim that the service rejected a recovery.
- Local backend regression rerun: `PYTHONPATH=../blueprint-deps:. python -m unittest discover -s tests -p 'test_*.py' -q` in recovery-development: Ran 65 tests, OK.
- Only BOARD_SENSE_DAILY_FREE_BOARD_LIMIT was set to 1, then same verified runtime commit d4ab82d4c6541d5a7bb79b7f3ce05aae88c1c291 redeployed to the isolated staging service. Restoration deployment ae14513c-5140-4087-8d9c-e3f0da148170 reached SUCCESS. Direct read-back: used_today=3, limit=1, remaining=0, day_utc=2026-12-16. Ledger was not reset.
- No receipt, raw report, private photo or key is included in this evidence commit.

## Gate status

| Gate | Status |
|---|---|
| Exactly one additional ledger deduction | PASS (2 to 3) |
| Fresh analysis HTTP delivery | HTTP 200 observed; body not independently available |
| Retained original receipt and independent SHA-256 | NOT VERIFIED |
| Exact live recoveries | NOT VERIFIED (no recovery POST observed) |
| Six fresh preview payloads | NOT VERIFIED |
| Zero additional recovery deductions | No recovery POST observed; ledger stayed 3; positive recovery test not exercised |
| Backend tests | PASS 65/65 |
| Normal staging limit and preserved ledger | PASS (3 used, limit 1, remaining 0) |
| Production and detector | Unchanged by this work |

Do not rerun an analysis under the previous approval; it has been consumed. The previous six-preview delivery and local recovery fixture proofs remain separate evidence, not proof of this fresh report. If the original receipt and independent checksum survive in the preceding runner's secure context, use only the recovery-only verifier before expiration. Otherwise the live gate remains unverified; no extra case may be made without fresh explicit approval.
