# Paid recovery staging rehearsal

Status: prepared, not deployed. T15 remains on hold.

## Candidate revisions

- Board Sense review: fdb81a67c2a0d169088b219b1d99e32b2b571235
- Scrap Radar market review: 7769a8092b9a9832504350a46673eeba84d214e6
- Current Board Sense staging snapshot: d6c526e7-4c56-4125-9ee5-a80ecb5edadd, commit 6cf7d6548b89c85e523e7a6bf9751c7dbc8d370b
- Current staging project 2234d220-b18a-4581-9043-9fd779677cc6, environment 848c24a5-ae95-4dbd-ad1e-63b05172304a

## Before deployment

Use isolated services and a separate durable market database with one writer instance. Verify the mounted volume survives restart. A writable path alone does not establish durability. Confirm both services point only to the sandbox resources. Keep the existing staging and production deployments unchanged. Record rollback snapshots and exact candidate hashes. Do not use production PayPal credentials, customer data or production domains.

Configure the pilot flags and a distinct shared bridge secret on both isolated services. Keep the report encryption key on Board Sense only and retain it securely for the recovery window. Use an owner-only PayPal sandbox account and verify its sandbox client configuration. Never include secrets or receipts in evidence.

Run `python paid_staging_preflight.py board` or `market` in the corresponding isolated environment. The script checks local configuration only. Independently verify host identity, storage persistence, secret agreement, owner restrictions and rollback. Stop if any check is uncertain.

## Rehearsal

1. Run the two regression suites and the socket-blocked cross-service rehearsal at the pinned revisions.
2. After approval of the isolated deployment and sandbox checkout, complete one owner-only sandbox checkout. Record the verified sandbox transaction and entitlement without recording credentials.
3. Run a synthetic report through an explicitly isolated integration harness. The current prototype is not connected to the public analysis route. Review and test that integration before any customer-path claim.
4. Retain the random receipt securely. Complete once, recover twice, and compare report hashes. Verify exactly one completed ledger entry and no extra allowance deductions. Test an interrupted response, an invalid receipt, tampered ciphertext and a failed analysis.
5. Confirm that a restart preserves the report and ledger. Capture redacted evidence and rollback results. Disable the pilot after the rehearsal.

## Release boundary

A sandbox pass does not establish production readiness. Review the production storage, retention, entitlement and quota policies, and the customer purchase-to-access path before T15 can pass. Do not promote or change production during this rehearsal.
