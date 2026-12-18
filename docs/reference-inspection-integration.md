# Isolated reference-inspection integration review

Base: d4ab82d4c6541d5a7bb79b7f3ce05aae88c1c291 (verified recovery backend).
Historical inspection modules: 25234b1 (reference-only code and approved registry metadata).
No deployment, alias, secret, allowance, archive, detector or physical-identity gate change.
The private archive was not read during this review.

## Server contract
- OFF by default; both environment names must be staging and
  BOARD_SENSE_REFERENCE_INSPECTION must equal 1. Existing tester authentication
  is mandatory. A public opt-in is rejected before claiming/reserving usage.
- POST /internal/reference-library/verify: bounded integrity verification; only
  counts and status are returned, never reference images, identifiers or errors.
- /analyze-case: optional reference_inspection=true only in automatic board
  mode. Duplicate or identity-blocked cases never call the reference scan.
  Reference output is top-level advisory evidence only, not an input to the
  grade, board identity, economics, or protected-recovery transaction.
- Private tester cases follow the existing tester bypass; do not promise
  protected public-receipt recovery for those cases.
- The high-detail registration module supplies only bounded visual landmark
  hints under the same explicit staging flag; exact duplicates are excluded.
- No frontend toggle has been enabled. A later integration needs a separately
  approved staging test and frontend origin/header verification.

## Local test evidence
16 new mocked access, status, and route contract tests passed. The baseline
local suite ran 82 discovered tests (71 passing and 11 errors due to unavailable
OpenCV); after integration it ran 98 (87 passing and the same 11 errors).
No OpenCV runtime, real archive, registration quality, deployment, or actual
staging request has been verified here. Full pinned-dependency CI and a
separately approved staging validation remain required before enabling.
