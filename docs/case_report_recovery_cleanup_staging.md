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

Reviewed current staging installation SQL (only after the recovery table and
health-gate draft have been applied):

```sql
create extension if not exists pg_cron;
select cron.schedule('board-sense-recovery-cleanup-staging','* * * * *',$job$
set local role service_role;
set local statement_timeout = '10s';
select public.run_board_sense_recovery_cleanup();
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
  The database now rejects new recovery-enabled completions if no successful
  cleanup heartbeat in the last two minutes, or expired backlog older than
  two minutes. Existing report reads are independent of health. API preflight
  integration and public error handling remain pending.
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

## Health gate staging update

Backend commit `f44162759b3f05e7f36a1dcfb27b74fd037d4ad2`: both GitHub
workflows passed with missing/stale/future heartbeat, backlog, failed purge,
and post-accounting rollback assertions. Existing 20 recovery races and
earlier allowance concurrency tests continued to pass.

Applied `case_report_recovery_health_draft.sql` only to staging. Confirmed
empty heartbeat means readiness false; RLS enabled and anonymous/authenticated
health grants denied. A rollback-only staged synthetic reservation while
unhealthy could not complete, create a report or deduct an allowance.
Updated the original named one-minute job (same job ID), not a duplicate.
The first heartbeat-enabled scheduled run succeeded at 21:18:00 UTC on
December 15, 2026; readiness became true, purge count zero, recovery table
empty. No API flag enabled and no production deployment.
