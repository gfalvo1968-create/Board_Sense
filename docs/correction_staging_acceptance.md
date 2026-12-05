# One-time correction: staging acceptance and release gates

Status: review only; no deployment, database migration or hosted project creation authorized by this document.

## Verified baseline

- Backend review PR 27: ecbc5261647563b6235a6239528aaacbd8890f38; backend CI 251 and PostgreSQL REST CI 11 passed.
- Frontend review PR 48 in scrap_radar_family: 86d80152f21a8bda8398362dc40ddd16d5b42683; frontend CI 168 passed.
- PostgreSQL CI 13 caught a syntax error in the proposed cleanup function. Corrected at d65f643f263b7aaa4aab118f98425d035634a374; verify new run before proceeding.
- Tests used synthetic recognition outcomes. Neither successful board recognition nor real customer billing behavior has been verified.

## Isolation and configuration

1. Confirm a separate hosted Supabase project, its owner and any cost with the owner before provisioning. Existing active Scrap Radar Family project is forbidden for this review; do not repurpose the inactive OSINT project.
2. Use a separate test-only persistent daily-usage table and the reviewed original claim function, plus the reviewed correction schema and functions. Use normal migrations after exact revisions pass CI. Verify privileges, RLS, service-only RPCs, and cleanup with synthetic rows. No real customer records.
3. Use a separate staging service or controlled staging window with a verified rollback revision. Configure SUPABASE_URL and BOARD_SENSE_CORRECTION_ISOLATED_URL to the same isolated project. Set a server-only service credential, independent random visitor and correction binding secrets, daily limit 1, and review flag true. Never print or commit credentials. No local fallback during review.
4. The frontend currently restricts receipt handling to the exact existing staging alias and wrapper. Before redirecting that alias, verify rollback, receipt redaction, API origin pinning, and agreement on the isolated test window. No production deployment.
5. Clear tester bypass and reference inspection for the anonymous acceptance test. Check allowance without consuming it. Use a fresh synthetic visitor/test network when necessary; never reset public production allowance.

## iPad acceptance tests

- Fresh anonymous usage: remaining 1; first eligible three-to-six view case consumes exactly one.
- Known eligible screening hold: one or two unknown flagged views and at least two retained confirmed PCB views. Receipt offered, retained originals locked, expiry displayed, all valuation and handoff withheld.
- Invalid/duplicate replacements: no recognition starts; original quota remains one. Receipt is not consumed by preflight validation. A mismatched retained image is refused server-side.
- Replace only flagged views; correct one time. Remaining stays zero and receipt status used. No second receipt, even if the correction still cannot establish identity.
- Attempt another normal analysis and receipt replay: denied. Test expiry, different visitor, double tap, and network failure. Never grant a free analysis on ambiguous failure.
- Verify receipt excluded from report events, diagnostic output, browser persistent storage and logs.
- Tester bypass behavior unchanged. Mixed boards, processors, ordinary uncertain identity, and user-confirmed identity do not receive correction authority.
- Verify independent board identity and grading gates remain intact. Corrections are not a guarantee of a combined grade.
- Verify private prior-day cleanup against isolated test data only; schedule only after explicit deployment review.

## Decision

NO-GO until latest CI, isolated configuration, live tests, and security review are verified. A hosted project is not yet provisioned. The current staging alias and production must remain unchanged until a controlled deployment is approved.
