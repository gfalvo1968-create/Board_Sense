"""Disposable PostgreSQL only: real encryption, concurrent completion and recovery."""
import hashlib
import os
import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import psycopg

from routes.case_report_recovery import open_report, receipt_hash, seal_report

DSN = os.environ["CASE_TEST_DSN"]
F = "a" * 64
KEY = secrets.token_bytes(32)  # disposable test key, never printed
REPORT = {"status": "success", "mode": "same_board_multi_photo",
          "allowance_consumed": True, "photo_count": 6,
          "views": [{"view_number": i + 1, "board_blueprint":
                     {"image_url": "data:image/jpeg;base64,c3ludGhldGlj"}} for i in range(6)]}
RESERVE = "select public.reserve_board_sense_case(%s,%s,%s,3)"
COMPLETE = "select public.complete_board_sense_case_with_report(%s,%s,%s,%s,%s,%s)"
READ = "select case_id,sealed_report from public.read_board_sense_recovery_report(%s,%s)"


def query(sql, args):
    with psycopg.connect(DSN) as conn:
        return conn.execute(sql, args).fetchone()


def race(args1, args2):
    barrier = Barrier(2)

    def worker(args):
        with psycopg.connect(DSN) as conn:
            conn.execute("set statement_timeout = '15s'")
            barrier.wait(timeout=10)
            return conn.execute(COMPLETE, args).fetchone()[0]

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(worker, args1)
        b = pool.submit(worker, args2)
        return a.result(), b.result()


def visitor():
    return hashlib.md5(uuid.uuid4().bytes).hexdigest()


def digest():
    return receipt_hash(secrets.token_hex(32))


def complete_args(case, v, limit, h):
    return (case, v, F, limit, h,
            seal_report(REPORT, key=KEY, visitor_hash=v, case_id=case, digest=h))


def verify_recovery(v, h, case):
    row = query(READ, (v, h))
    assert row is not None and row[0] == case, "winner must own recovery record"
    assert open_report(row[1], key=KEY, visitor_hash=v, case_id=case, digest=h) == REPORT


def verify_count(v, count):
    assert query("select board_count from public.board_sense_public_daily_usage where visitor_hash=%s",
                 (v,))[0] == count
    assert query("select count(*) from public.board_sense_recovery_reports where visitor_hash=%s",
                 (v,))[0] == count


for _ in range(10):
    # Same physical case: racing different recovery receipts, only one can win.
    v = visitor()
    case = query(RESERVE, (v, F, 1))[0]
    h1, h2 = digest(), digest()
    result = race(complete_args(case, v, 1, h1), complete_args(case, v, 1, h2))
    assert sorted(result) == [False, True], result
    winner, loser = (h1, h2) if result[0] else (h2, h1)
    verify_recovery(v, winner, case)
    assert query(READ, (v, loser)) is None
    verify_count(v, 1)

    # Same visitor and receipt, different reserved cases: only one can charge.
    v = visitor()
    c1, c2 = query(RESERVE, (v, F, 2))[0], query(RESERVE, (v, F, 2))[0]
    h = digest()
    result = race(complete_args(c1, v, 2, h), complete_args(c2, v, 2, h))
    assert sorted(result) == [False, True], result
    won, lost = (c1, c2) if result[0] else (c2, c1)
    verify_recovery(v, h, won)
    assert query("select state,recovery_receipt_hash from public.board_sense_case_reservations where case_id=%s",
                 (lost,)) == ("processing", None)
    verify_count(v, 1)
    # The unused reservation remains valid with its own fresh receipt.
    fresh = digest()
    assert query(COMPLETE, complete_args(lost, v, 2, fresh))[0] is True
    verify_recovery(v, fresh, lost)
    verify_count(v, 2)

print("Recovery concurrency assertions passed: 20 races, exact decrypted report matches, no extra charges")
