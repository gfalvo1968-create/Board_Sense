"""Run only against disposable PostgreSQL with draft RPCs installed."""
import os
import uuid
import hashlib
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import psycopg

DSN = os.environ["CASE_TEST_DSN"]
F = "a" * 64

def query(sql, args):
    with psycopg.connect(DSN) as conn:
        return conn.execute(sql, args).fetchone()[0]

def race(sql1, args1, sql2, args2):
    barrier = Barrier(2)
    def worker(sql, args):
        with psycopg.connect(DSN) as conn:
            conn.execute("set statement_timeout = '15s'")
            barrier.wait(timeout=10)
            return conn.execute(sql, args).fetchone()[0]
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(worker, sql1, args1)
        b = pool.submit(worker, sql2, args2)
        return a.result(), b.result()

def visitor():
    return hashlib.md5(uuid.uuid4().bytes).hexdigest()

reserve = "select public.reserve_board_sense_case(%s,%s,1,3)"
claim = "select allowed from public.claim_board_sense_free_use(%s,1)"
confirm = "select public.begin_board_sense_case_confirmation(%s,%s,%s)"
complete = "select public.complete_board_sense_case(%s,%s,%s,1)"
for _ in range(10):
    v = visitor()
    a,b = race(reserve,(v,F),reserve,(v,F))
    assert (a is None) != (b is None), (a,b)
    c = a or b
    assert query(claim,(v,)) is False
    assert query("select public.transition_board_sense_case(%s,%s,%s,'awaiting_confirmation')",(c,v,F))
    assert sorted(race(confirm,(c,v,F),confirm,(c,v,F))) == [False,True]
    assert race(complete,(c,v,F),complete,(c,v,F)) == (True,True)
    assert query("select board_count from public.board_sense_public_daily_usage where visitor_hash=%s",(v,)) == 1
    v = visitor()
    a,b = race(reserve,(v,F),claim,(v,))
    assert (a is not None) != b, (a,b)
print("Concurrency assertions passed: 10 rounds")
