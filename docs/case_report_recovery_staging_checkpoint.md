# Protected six-photo report recovery — staging checkpoint

Verified Dec 15, 2026 Eastern (Dec 16 UTC).

- Backend repository: `gfalvo1968-create/Board_Sense`
- Branch: `release/launch-candidate-20261211`
- **Tested and deployed code commit:** `62a4995519ec70af29c783d06341892a3d21be0b`
- Isolated Railway staging deployment: `4584408a-4106-4f52-a3d6-66569750c149` — SUCCESS.
- GitHub Actions: Launch private headers (49696818430) and Case allowance concurrency (49696818379) — both success.
- Local route/codec/bridge regression: 53 passing tests (local image dependency stubbed only for mocked route tests; CI installed real dependencies).

## Real staging HTTP and ledger evidence

Used the six approved original Test 130 photographs. Public anonymous path, no tester bypass, no quota reset or fabricated results. Receipt generated before first request; same receipt reused on confirmation. The original delivery was received and then deliberately discarded to simulate missing delivery; this was an API test, not a forced network disconnect or browser test.

| Step | Result | Allowance used |
|---|---|---:|
| Baseline | staging allowed; one available | 0 |
| Initial analysis | HTTP 200, IDENTITY_UNCERTAIN, withheld report and paused case | 0 |
| Explicit same-board confirmation, identical six images | HTTP 200, OPERATOR_CONFIRMED_SAME_BOARD, six views, General PCB | 1 |
| Recovery POST #1 | HTTP 200, exact canonical report match | 1 |
| Recovery POST #2 | HTTP 200, exact canonical report match | 1 |
| Incorrect receipt | HTTP 404; no report | 1 |
| Final allowance and independent staging SQL | one completed case, one stored report, one allowance | 1 |

Actual report: 1,177,185 response bytes, all six numbered views, four available blueprint previews, neutral photo labels. Original and both recovered canonical JSON SHA-256:
`588aaf2b61b4efa3dbf85d55905ff62251299c01339fbe922c530576e0c62342`.
No-store applied to analysis and successful recovery. Malformed recovery receipt returned 400. Staging ledger confirmed encrypted envelope 1,177,217 bytes, exactly 900 seconds TTL, and cleanup readiness true. No raw originals or receipt/key included in the repository.

## Remaining gates

This checkpoint verifies the actual HTTP analysis/recovery workflow and accounting, not the browser receipt storage/recovery UI or a real network-disconnect exercise. Four previews were available in this case; six rendered/marked previews and Au/Ag accuracy remain separate verification gates. The staging recovery flag was enabled solely for this isolated test (default off in code); existing browser client requires integration before general use. No production deployment, database migration or setting changed.
