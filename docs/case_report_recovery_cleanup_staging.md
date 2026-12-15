# Recovery cleanup — staging runbook

## Status

Verified on isolated SPIKE Correction Staging, December 15, 2026. Applied
the CI-verified transaction draft from backend commit
`b1c14fc21e4d9da6bb8b3a6e2d713de71386fa04` and enabled pg_cron 1.6.4.
The API remains pinned to its previous build: report recovery is not enabled
and no customer report has been stored by this work. No production changes.

## Scheduler

Staging job name: `board-sense-recovery-cleanup-staging`. Runs once per minute,
processes at most 100 expired rows per run, and executes the purge RPC under
the service role. The command contains no receipt, key, report or personal data.

Reviewed installation SQL (only after the staging recovery table exists):

```sql
create extension if not exists pg_cron;
select cron.schedule('board-sense-recovery-cleanup-staging','* * * * *',$job$
set local role service_role;
set local statement_timeout = '10s';
select public.purge_board_sense_recovery_reports(100);
$job$);
```

Do not install a production job yet. Never update cron.job directly.
If a staging job must be stopped, use the named unschedule RPC:
`select cron.unschedule('board-sense-recovery-cleanup-staging');`
Only stop after disabling any report writes and ensuring expired data is
handled by an authorized cleanup operator.

## Verified evidence

- Before scheduled run: two synthetic records, one already expired.
  Expired read returned zero rows; unexpired read returned one row.
  No daily allowance records originated from synthetic fixtures.
- First scheduled run succeeded at the next minute boundary
  (verified 2026-12-15 21:12:07 UTC). Expired record no longer existed;
  unexpired record still existed and could be read.
- Deleted only the two specific synthetic fixtures and their parent
  reservations after the check. Confirmed zero remaining recovery rows,
  zero synthetic reservation rows and zero synthetic usage rows.
- Public/anonymous and authenticated table and purge permissions denied.
  Service role can purge but cannot update/replace reports. RLS intentionally
  enabled without public policies; the security advisor returned an INFO
  notice for this intentional no-policy configuration, not a public grant.

## Before enabling API storage

- Inspect latest successful execution, current backlog, and oldest expired
  row with aggregate-only checks. No customer payload or receipt in monitoring.
  Proposed operational thresholds: stop new recovery-enabled completions if
  no successful run in the last two minutes, or expired backlog older than
  two minutes; preserve read cutoff for existing reports. These are proposed
  thresholds, NOT yet automated health gates.
- Review database storage limits, actual six-photo report sizes, and purge
  throughput. One-minute polling and a 100-row batch are provisional.
- Verify scheduled run retention/monitoring and backups separately. The
  15-minute window is enforced on report reads, even if scheduled deletion
  falls behind. Deletion of an active row is not a guarantee that database
  backups, write-ahead logs or other retained encrypted copies are erased
  within 15 minutes. Do not promise that.
- No production deploy until end-to-end lost-response testing, payload audit,
  secure browser receipt creation, feature flag, throttling, encryption key
  configuration, and operational health gating are verified.

```sql
-- Authorized operator only; aggregate status, no customer data.
select j.active, j.schedule, max(d.end_time) filter(where d.status='succeeded')
  as last_success
from cron.job j left join cron.job_run_details d on d.jobid=j.jobid
where j.jobname='board-sense-recovery-cleanup-staging'
group by j.active,j.schedule;

select count(*) filter(where expires_at<=clock_timestamp()) as expired_count,
       min(expires_at) filter(where expires_at<=clock_timestamp()) as oldest_expired_at
from public.board_sense_recovery_reports;
```
