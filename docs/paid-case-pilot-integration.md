# Paid case integration review

This is an isolated staging-only API pilot. It is disabled by default and has no public UI or production rollout.

The analysis endpoint is POST /pilot/paid/analyze-case. The recovery endpoint is POST /pilot/paid/recover-case. Both accept the original 2–6 photos as multipart files and require a customer bearer token plus X-Board-Sense-Paid-Intent, X-Board-Sense-Paid-Request-Id (canonical UUIDs), and X-Board-Sense-Recovery-Receipt (32 random bytes encoded as lowercase hex). The caller must retain the request ID and receipt securely before submission and keep the same photos for recovery. Never log tokens or receipts.

The server verifies entitlement through the signed market bridge, binds the reservation to the photo fingerprint, and stores a minimized encrypted report. Recovery reads the stored report without analyzing or reserving again. A blocked same-board review may be confirmed by resubmitting the identical photos with operator_same_board_confirmation=true and case_id equal to the original request ID. A completed case cannot be analyzed again under that ID.

Activation requires both environment names to be staging and all three paid pilot flags enabled, along with the isolated market origin, bridge secret and report recovery key. Configure secrets through the hosting secret store. Keep the public free allowance and production services unchanged.

Run unit tests with python -m unittest discover -s tests -p test_paid_pilot_route.py. The optional cross-service rehearsal requires the matching Scrap Radar review checkout on PYTHONPATH and a synthetic customer_auth_config.json. Run python -m tools.paid_case_cross_service_rehearsal from the Board Sense checkout. It uses a temporary database, a simulated PayPal provider and identity, and blocks external sockets. The analyzer is mocked in the route rehearsal. No real payments or analyses are performed.
