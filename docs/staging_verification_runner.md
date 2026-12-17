# Approval-gated one-case staging verification runner

Scope: Board Sense Launch Staging only. Added scripts/tests/docs; no runtime, production, outline detector, database, or ledger-reset changes. Offline verification: 65 original tests + 18 new runner tests = 83 passing. The older real FastAPI protected recovery/codec test remains in the 65. The new orchestration tests use isolated simulated allowance/analysis/recovery and exercise durable AES-GCM encryption, original hash, exact two reads, all six previews, restoration on errors/interruption, no retries, recovery-only resumption, and pinned CLI scope. No actual live positive test was run.

## Preferred mode: no staging configuration change

Read-only preflight on December 17, 2026 UTC: staging deployment ae14513c-5140-4087-8d9c-e3f0da148170 SUCCESS, verified commit d4ab82d4c6541d5a7bb79b7f3ce05aae88c1c291; live allowance used=0, limit=1, remaining=1. No analysis was run. All six original inputs match the pinned hashes.

When that baseline remains 0/1, use `--normal-limit-only --expected-used 0` after fresh owner approval. This mode cannot increase quota, invoke the CLI, or deploy; the controller only reads the staging endpoint and requires limit=1. A hard interruption cannot leave the daily limit raised by this runner. Both successful and failed local simulations verify no configuration mutations. Recheck live deployment and quota before running; abort if day, visitor, used count or limit differ from the expected snapshot.

For a trusted noninteractive execution host only, `--private-key-file /private/key` is supported with normal-limit-only or recover-only. It requires a regular owner-only file with a strong secret, refuses symlinks or group/other permissions, and never prints the key. Generate it securely on the host and store it apart from the journal. The explicit approval flag still requires actual fresh permission from Jerry before invocation; noninteractive mode does not confer permission. Remove the key when the receipt has been deleted or expired. Never place the key or the encrypted receipt in Git or Library.

## Before a separately authorized live run

- Python 3.12, Pillow, cryptography, curl, authenticated Railway CLI with staging-only access, and the verified runtime commit d4ab82d4c6541d5a7bb79b7f3ce05aae88c1c291 are required. The local Railway CLI was unavailable during preparation; its live command compatibility/config deployment behavior must be preflight checked read-only before approval/use **if temporary quota mutation is needed**. Normal-limit-only mode avoids the CLI entirely. The adapter refuses an unexpected runtime commit, uses explicit project/environment/service IDs, does not pull source, and requires a new SUCCESS deployment and live allowance read-back. If the CLI's ordinary redeploy does not pick up the new variable or reports an unexpected schema, stop and restore through the scoped Railway control plane; never infer success.
- Use the known six Test 130 original JPEG files, in chronological order. Their SHA-256 hashes are pinned; the two unmarked reference preview hashes and four other prior verified preview hashes are also pinned. It is not a general arbitrary-board tester. Confirm staging ledger day and used count right before asking Jerry for new explicit approval.
- Use a **persistent, private, non-synced, non-repository directory** on a trusted host; do not put the journal in the Library, Git, workspace scratch scheduled for deletion, or shared storage. Choose a strong unique passphrase and retain it securely outside this program. No receipt on the command line, in the environment, stdout or Git. New journal directory must not exist. A host loss or SIGKILL cannot be handled by Python; an independent operator should monitor the staging limit and journal. The lock covers the same journal directory, not different hosts/runs: do not run concurrently.
- The runner requires explicit approval from Jerry and the approval flag plus interactive confirmation, except that a trusted noninteractive normal-limit host may use the private key file option following approval. No live invocation is authorized by preparation.

Example after fresh approval (replace the day/count/paths with the verified values):

```sh
python -m scripts.staging_verification_runner --journal /private/persistent/srf-case-unique \
  --approve-one-live-case --normal-limit-only --expected-used 0 --expected-day YYYY-MM-DD \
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

Expected 83/83 passing with dependencies installed; original 65 files/tests unchanged. No network or live allowance was used in the local suite. The exact Railway adapter still requires read-only CLI preflight and fresh owner permission before a live test.
