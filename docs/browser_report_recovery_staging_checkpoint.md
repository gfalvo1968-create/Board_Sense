# Browser report recovery — verified staging checkpoint

Verified Dec 15, 2026 Eastern (Dec 16 UTC).

## Exact source and deployments

- Frontend repo: `gfalvo1968-create/scrap_radar_family`
- Frontend branch: `release/blueprint-compatibility-20261211`
- Frontend tested code commit: `73c2e3e8d98d51b21aabe67fba770b315387c47e`
- Frontend GitHub Actions run: `49698592404` — all seven workflow test steps succeeded, including the two Chromium fixtures and existing interrupted-case/duplicate/report-view coverage.
- Vercel preview deployment `dpl_7v1NfWN2eatzJ9AwVJJBNzTNMuDC`, READY, target null (preview, not production). Existing allowlisted branch alias resolves to this commit. Preview requires its existing authentication.
- Backend code commit `62a4995519ec70af29c783d06341892a3d21be0b` on `release/launch-candidate-20261211`; staging deployed documentation-only successor `dd33a5b504b120dbed885ad27fa17c7c2328d7fb`. Backend Python/tests unchanged. All 53 existing local tests rerun successfully (OpenCV stub limited to mocked route tests; existing backend CI used real dependencies).

## Feature and safeguards

Browser generates a 256-bit cryptographic receipt before analysis, keeps it in memory only, reuses it for the same-photo confirmation, and retains it after an ambiguous response. Recover completed report POSTs only the receipt to the exact isolated staging endpoint. Client does not place the receipt in URLs, browser storage, console logs or report; end-to-end infrastructure logging configuration is a separate verification gate. Protected mode blocks a second analysis while receipt is pending; explicit new case/reset clears it. Recovered report is validated and routed through the ordinary six-view renderer. Missing, malformed and throttled recovery responses cannot display a report; stale responses after reset are ignored. Production wrapper has no staging feature flag, and client hard-checks staging API origin.

## Test evidence

Real approved Test 130 six photographs, public anonymous allowance path (no tester bypass). Jerry approved raising only isolated staging daily limit from one to two for one additional case, without altering the existing ledger. Railway staging test deployment `fec7cb56-4d86-4550-aa62-aba6e929b6f7` SUCCESS.

- Live implementation transport test: executed actual frontend tray in Node VM with the real staging HTTP endpoint through a local fault-injection proxy. Proxy captured the full upstream completed response and deliberately destroyed its downstream HTTP socket after a transmitted prefix, forcing the client fetch to reject; the tray was not given the completed JSON. It then called its real recovery handler. Separate GitHub Chromium fixture clicked the actual recovery button and verified the six report cards and no resubmission with simulated transport. This combination is not a manual live-browser interaction.
- Baseline: used 1 of 2.
- Initial six-photo request: HTTP 200 IDENTITY_UNCERTAIN; paused and withheld report, used 1 of 2.
- Same receipt and identical photographs on explicit confirmation: HTTP 200 OPERATOR_CONFIRMED_SAME_BOARD; one case completed, used 2 of 2.
- Downstream socket interrupted after upstream completion; tray presented recovery controls, retained six photos and blocked attempted re-analysis.
- Recovery request: HTTP 200, 1,177,185 bytes. Exact original/recovered raw HTTP response SHA-256: `659d61b45819e12674b1bdfb4cdea7184a2982e8ee2f788c74d026c4e6628dbe`.
- Final ledger: used 2 of 2, two total completed cases today, exactly one new encrypted report linked to this case, 1,177,217 encrypted bytes, 900-second TTL, cleanup ready. **Zero extra analysis requests and zero allowance deductions during recovery.**
- Live CORS OPTIONS: both analysis and recovery accepted the exact existing Vercel staging branch origin and GitHub Pages origin, including the receipt header.
- Original normal limit restored to one on isolated staging deployment `219621a5-88e5-4b6e-be2e-c16c7dcaf3b5` SUCCESS. Actual post-restore free-usage returned used_today=2, limit=1, remaining=0, allowed=false, preserving ledger. Normal daily reset remains unchanged.
- No production modifications, no user photo files or receipt/key committed, no requirement to bypass Vercel preview authentication.

## Remaining scope

The button works for an interrupted connection in the existing tab; refreshing/closing the tab loses the in-memory receipt. The 15-minute report expiry and visitor binding remain enforced by the backend. Live manual or fully browser-driven staging smoke test can follow after normal allowance reset; no further analysis was run. Six blueprint availability and Au/Ag accuracy are separate gates.
