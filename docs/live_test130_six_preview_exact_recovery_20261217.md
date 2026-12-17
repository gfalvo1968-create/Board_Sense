# Live Test 130 six-preview exact recovery — PASS

Date: December 17, 2026 Eastern / UTC ledger 2026-12-17. Owner explicitly approved exactly one live six-photo staging analysis using the existing 0/1 allowance, no increase, two recovery reads. All work isolated to staging. Runtime deployment ae14513c-5140-4087-8d9c-e3f0da148170 SUCCESS before and after; runtime commit d4ab82d4c6541d5a7bb79b7f3ce05aae88c1c291 unchanged. No production, detector, quota configuration or ledger-reset changes.

Runner evidence branch commit 7a08743fc34f623f2cdb40f13a390660c2b8e0a0 includes individual recovery allowance snapshots. All six original input SHA-256 hashes matched pinned Test 130 inputs. Local regression suite 83/83 before and after, including the original 65.

## Original delivery and interruption

The initial analysis POST paused for explicit same-board identity confirmation with no deduction. The runner verified the unchanged baseline before sending the bound confirmation using the same six inputs, case ID and receipt. The confirmation delivered HTTP 200 and the completed report; independent canonical and raw hashes were saved immediately from the original delivery. The safety reviewer interrupted the process when it saw two POSTs, but the per-case allowance and read-only telemetry confirmed only one completed charged case. Journal lock was released, the encrypted original receipt and independent hashes survived. Read-only restore-only checked limit=1 (no configuration mutations), and the recovery-only mode resumed without submitting any analysis. It accepted the original receipt, checked same visitor/day, ran exactly two recoveries and independently checked the hashes and preview contract. Exit code 0, result pass. The encrypted receipt was retained until both recoveries succeeded, then removed per documented cleanup; no secret receipt/key or report body committed.

## Verified allowance

| Point | Used | Limit | Remaining |
|---|---:|---:|---:|
| Before original analysis | 0 | 1 | 1 |
| After completed case / before recovery | 1 | 1 | 0 |
| Recovery read 1 before → after | 1 → 1 | 1 | 0 |
| Recovery read 2 before → after | 1 → 1 | 1 | 0 |
| Final independent read-back | 1 | 1 | 0 |

Exactly one charged case, zero recovery deductions, no further analysis, no limit increase. Original canonical report SHA-256: `373d4a747aa3add6ca5e9b200e782e4c94a2d7efe34c9c59168c2c4d23f62258`. Original raw response SHA-256: `ee34d876d43ae0e5b7e4e9846a638a4d19aa9806569679d049a5303f6ce2f225`. Both recovery bodies hash to the identical raw SHA-256; both canonical digests matched the original. Both responses HTTP 200 and no-store. Six preview hashes and marker counts independently verified in both reads (which are byte-identical to the original); four mapped previews, two unmarked references (photos 3 and 6), no fabricated markers.

| Photo | JPEG SHA-256 | Markers |
|---|---|---:|
| 1 | `fbbccfd00612243219c79339eb15bc8c271ea053ee928fe63ec44705396afe8b` | 8 |
| 2 | `10cfdb897338caecc0f498fd18beeadbb2eaa188f51c51dc69ad8b9a4ed7fa0a` | 0 |
| 3 | `3abc5fbc9df18f0f44cb1c425b4f6d0febd462c68b534bc001a6221ec7408370` | 0 |
| 4 | `5ca5cf9c21bb31eb8ebea77c6466e824d798fa1cda9ef3bf2f5842fd7007d7d2` | 4 |
| 5 | `c72bbc4be612946613ba6511f6a04c6193829a64c1c9feb718afd55a8d1b5f0a` | 5 |
| 6 | `eecda3f58f2826122ade41dfaa8ad34aa6c9ac9ee7df1f21153c9f2e34d3ff85` | 0 |

## Railway HTTP telemetry

| Timestamp | Request | HTTP |
|---|---|---:|
| 2026-12-17 19:03:34.940 UTC | POST /analyze-case | 200 |
| 2026-12-17 19:03:59.277 UTC | POST /analyze-case | 200 |
| 2026-12-17 19:04:56.082 UTC | POST /recover-case | 200 |
| 2026-12-17 19:05:07.195 UTC | POST /recover-case | 200 |

Two POSTs to analyze-case comprise the initial identity pause and bound confirmation, not two charged analyses; no analysis POST during recovery. Two recovery POSTs confirmed by Railway telemetry. Read-only final allowance verified at 19:05:34 UTC.

## Sanitized machine evidence

```json
{
  "analysis_posts": 2,
  "baseline": {
    "day_utc": "2026-12-17",
    "limit": 1,
    "remaining": 1,
    "used_today": 0
  },
  "original_previews": [
    [
      1,
      "fbbccfd00612243219c79339eb15bc8c271ea053ee928fe63ec44705396afe8b",
      8
    ],
    [
      2,
      "10cfdb897338caecc0f498fd18beeadbb2eaa188f51c51dc69ad8b9a4ed7fa0a",
      0
    ],
    [
      3,
      "3abc5fbc9df18f0f44cb1c425b4f6d0febd462c68b534bc001a6221ec7408370",
      0
    ],
    [
      4,
      "5ca5cf9c21bb31eb8ebea77c6466e824d798fa1cda9ef3bf2f5842fd7007d7d2",
      4
    ],
    [
      5,
      "c72bbc4be612946613ba6511f6a04c6193829a64c1c9feb718afd55a8d1b5f0a",
      5
    ],
    [
      6,
      "eecda3f58f2826122ade41dfaa8ad34aa6c9ac9ee7df1f21153c9f2e34d3ff85",
      0
    ]
  ],
  "original_raw_sha256": "ee34d876d43ae0e5b7e4e9846a638a4d19aa9806569679d049a5303f6ce2f225",
  "original_sha256": "373d4a747aa3add6ca5e9b200e782e4c94a2d7efe34c9c59168c2c4d23f62258",
  "per_recovery_allowance": [
    {
      "after": {
        "day_utc": "2026-12-17",
        "limit": 1,
        "remaining": 0,
        "used_today": 1
      },
      "before": {
        "day_utc": "2026-12-17",
        "limit": 1,
        "remaining": 0,
        "used_today": 1
      },
      "http": 200,
      "read": 1
    },
    {
      "after": {
        "day_utc": "2026-12-17",
        "limit": 1,
        "remaining": 0,
        "used_today": 1
      },
      "before": {
        "day_utc": "2026-12-17",
        "limit": 1,
        "remaining": 0,
        "used_today": 1
      },
      "http": 200,
      "read": 2
    }
  ],
  "quota_mode": "read_only_normal_limit",
  "receipt_sha256": "72a1c2571585f31f65d91e53e2f804839fae4420e9298a94d64bb9510984ba0d",
  "recovered_raw_sha256": [
    "ee34d876d43ae0e5b7e4e9846a638a4d19aa9806569679d049a5303f6ce2f225",
    "ee34d876d43ae0e5b7e4e9846a638a4d19aa9806569679d049a5303f6ce2f225"
  ],
  "recovery_attempts": 2,
  "recovery_evidence": {
    "day_utc": "2026-12-17",
    "limit": 1,
    "marker_counts": [
      8,
      0,
      0,
      4,
      5,
      0
    ],
    "preview_count": 6,
    "recoveries": 2,
    "remaining": 0,
    "report_sha256": "373d4a747aa3add6ca5e9b200e782e4c94a2d7efe34c9c59168c2c4d23f62258",
    "result": "exact_recovery",
    "used_after": 1,
    "used_before": 1
  },
  "restore_pending": false,
  "restored": {
    "day_utc": "2026-12-17",
    "limit": 1,
    "remaining": 0,
    "used_today": 1
  },
  "result": "pass",
  "resumed_recovery": true,
  "scope": "staging"
}
```
