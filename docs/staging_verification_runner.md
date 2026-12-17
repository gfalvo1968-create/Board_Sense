# Approval-gated one-case staging verification runner

Scope: Board Sense Launch Staging only. Added scripts/tests/docs; no runtime, production, outline detector, database, or ledger-reset changes. Offline verification: 65 original tests + 14 new runner tests = 79 passing. The older real FastAPI protected recovery/codec test remains in the 65. The new orchestration tests use isolated simulated allowance/analysis/recovery and exercise durable AES-GCM encryption, original hash, exact two reads, all six previews, restoration on errors/interruption, no retries, recovery-only resumption, and pinned CLI scope. No actual live positive test was run.

## Before a separately authorized live run

- Python 3.12, Pillow, cryptography, curl, authenticated Railway CLI with staging-only access, and the verified runtime commit d4ab82d4c6541d5a7bb79b7f3ce05aae88c1c291 are required. The local Railway CLI was unavailable during preparation; its live command compatibility/config deployment behavior must be preflight checked read-only before approval/use. The adapter refuses an unexpected runtime commit, uses explicit project/environment/service IDs, does not pull source, and requires a new SUCCESS deployment and live allowance read-back. If the CLI's ordinary redeploy does not pick up the new variable or reports an unexpected schema, stop and restore through the scoped Railway control plane; never infer success.
- Use the known six Test 130 original JPEG files, in chronological order. Their SHA-256 hashes are pinned; the two unmarked reference preview hashes and four other prior verified preview hashes are also pinned. It is not a general arbitrary-board tester. Confirm staging ledger day and used count right before asking Jerry for new explicit approval.
- Use a **persistent, private, non-synced, non-repository directory** on a trusted host; do not put the journal in the Library, Git, workspace scratch scheduled for deletion, or shared storage. Choose a strong unique passphrase and retain it securely outside this program. No receipt on the command line, in the environment, stdout or Git. New journal directory must not exist. A host loss or SIGKILL cannot be handled by Python; an independent operator should monitor the staging limit and journal. The lock covers the same journal directory, not different hosts/runs: do not run concurrently.
- The runner will require the explicit approval flag and interactive confirmation. No live invocation is authorized by preparation.

Example after fresh approval (replace the day/count/paths with the verified values):

```sh
python -m scripts.staging_verification_runner --journal /private/persistent/srf-case-unique \
  --approve-one-live-case --expected-used 3 --expected-day YYYY-MM-DD \
  /private/photos/photo1.jpg /private/photos/photo2.jpg /private/photos/photo3.jpg \
  /private/photos/photo4.jpg /private/photos/photo5.jpg /private/photos/photo6.jpg
```

Check evidence.json for result=pass, exactly two matching raw SHA-256 hashes, six preview hashes, original canonical SHA-256, same visitor and UTC day, one analysis deduction and zero recovery deductions, restored limit 1 and unchanged used count. The identity gate can require one bound confirmation POST (not a second case). Ambiguous writes/reads are never retried automatically. Report bodies are not stored. Successful cleanup removes the encrypted receipt; failed tests retain it encrypted until diagnosis/expiry.

## Interruptions and cleanup

The receipt is encrypted with AES-256-GCM using a scrypt-derived passphrase key, and the journal is committed atomically with fsync before any quota change; independent report digests are committed immediately after original delivery. The finally block restores the normal limit on ordinary failures and handled SIGINT/SIGTERM, retries only the idempotent restoration once, verifies the live limit and records the final ledger. Unverified restoration leaves restore_pending=true. Hard process kill, host loss, credential/network loss or provider outage can prevent automatic restoration; the independent operator must use the documented restore-only path or Railway control plane without delay.

```sh
python -m scripts.staging_verification_runner --journal /private/persistent/srf-case-unique --restore-only
```

This takes no receipt and submits no analysis or recovery. It restores only the known staging variable and confirms live limit=1. If the original digest and receipt survived and **zero recovery attempts** were recorded, after restoration use the same visitor network identity and within the server's original report expiry:

```sh
python -m scripts.staging_verification_runner --journal /private/persistent/srf-case-unique --recover-only
```

Recovery-only requires the original passphrase, prior independent original digests, same ledger/day/visitor, normal staging limit and zero prior recovery attempts. It will not attempt analysis, increase quota, or guess a receipt. A partially attempted recovery must not be replayed as two fresh successful reads; document the incomplete result. Remove the encrypted journal receipt after expiry if not already removed; retain nonsecret evidence separately.

## Local tests

```sh
python -m unittest discover -s tests -p 'test_*.py' -q
```

Expected 79/79 passing with dependencies installed; original 65 files/tests unchanged. No network or live allowance was used in the local suite. The exact Railway adapter still requires read-only CLI preflight and fresh owner permission before a live test.
