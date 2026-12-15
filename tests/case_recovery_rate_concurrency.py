"""Disposable PostgreSQL only: shared per-minute limits across simultaneous sessions."""
import hashlib
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import psycopg

DSN = os.environ["CASE_TEST_DSN"]
SQL = "select admitted,case_id,sealed_report from public.read_board_sense_recovery_report_limited(%s,%s)"
RECEIPT = "a" * 64

def visitor():
    return hashlib.md5(uuid.uuid4().bytes).hexdigest()

def query(sql, params=()):
    with psycopg.connect(DSN) as conn:
        return conn.execute(sql, params).fetchone()

def clear_rate_fixtures():
    # This file runs ONLY in the disposable database in CI.
    with psycopg.connect(DSN) as conn:
        conn.execute("delete from public.board_sense_recovery_request_windows")

def await_safe_minute():
    sec = float(query("select extract(second from clock_timestamp())")[0])
    if sec > 48:
        time.sleep(60-sec+0.3)

def race(visitors):
    barrier = Barrier(len(visitors))
    def worker(v):
        with psycopg.connect(DSN) as conn:
            conn.execute("set statement_timeout='15s'")
            barrier.wait(timeout=15)
            row = conn.execute(SQL,(v,RECEIPT)).fetchone()
            assert row[1:] == (None,None), "random receipt must not find a report"
            return row[0]
    with ThreadPoolExecutor(max_workers=len(visitors)) as pool:
        return list(pool.map(worker,visitors))

clear_rate_fixtures()
await_safe_minute()
v=visitor()
assert sum(race([v]*10)) == 5, "duplicate simultaneous requests bypassed visitor cap"
assert query("select request_count from public.board_sense_recovery_request_windows where bucket=%s",(v,))[0] == 5
assert query("select count(*) from public.board_sense_public_daily_usage where visitor_hash=%s",(v,))[0] == 0
clear_rate_fixtures()
await_safe_minute()
visitors=[visitor() for _ in range(35)]
assert sum(race(visitors)) == 30, "simultaneous requests bypassed global cap"
assert query("select request_count from public.board_sense_recovery_request_windows where bucket='global'")[0] == 30
assert query("select count(*) from public.board_sense_recovery_request_windows where bucket<>'global'")[0] == 30
assert query("select count(*) from public.board_sense_public_daily_usage where visitor_hash=any(%s)",(visitors,))[0] == 0
clear_rate_fixtures()
print("Recovery request concurrency: 45 simultaneous test requests across two rounds; admission counts 5/10 and 30/35")
