"""Isolated receipt lifecycle tests. No live quota or database access."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from support_correction_ledger import TestCorrectionLedger, upload_binding


class CorrectionLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "test-corrections.sqlite"
        self.ledger = TestCorrectionLedger(self.path)
        self.now = datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc)
        self.visitor = "a" * 32
        self.claim = self.ledger.reserve_original(visitor=self.visitor, now=self.now)
        self.assertIsNotNone(self.claim)
        self.key = b"k" * 32  # Synthetic test key only.
        self.views = [upload_binding(self.key, bytes([i])) for i in range(6)]
        self.new_views = self.views[:4] + [
            upload_binding(self.key, bytes([i])) for i in (6, 7)]
        self.identity = {"status": "NON_BOARD_VIEW_REQUIRES_RETAKE",
                         "block_reconciliation": True,
                         "unsupported_views": [{"view": 5, "mode": "unknown"},
                                               {"view": 6, "mode": "unknown"}]}

    def issue(self, **overrides):
        args = dict(visitor=self.visitor, claim_id=self.claim,
                    claim_day=self.now.date().isoformat(), now=self.now,
                    identity=self.identity, view_digests=self.views,
                    view_modes=["board"] * 4 + ["unknown"] * 2)
        args.update(overrides)
        return self.ledger.issue(**args)

    def redeem(self, receipt, **overrides):
        args = dict(receipt=receipt, visitor=self.visitor, now=self.now,
                    submitted=self.new_views)
        args.update(overrides)
        return self.ledger.redeem(**args)

    def test_valid_retry_is_single_use_and_persists_across_restart(self):
        receipt = self.issue()
        self.assertIsNotNone(receipt)
        self.ledger = TestCorrectionLedger(self.path)
        self.assertTrue(self.redeem(receipt))
        self.assertEqual(self.ledger.usage(visitor=self.visitor, now=self.now), 1)
        self.ledger = TestCorrectionLedger(self.path)
        self.assertFalse(self.redeem(receipt))
        self.assertIsNone(self.issue())
        self.assertIsNone(self.issue(claim_id="another-claim-0002"))

    def test_concurrent_issue_and_redeem_have_one_winner(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            receipts = list(pool.map(lambda _: self.issue(), range(16)))
        winners = [r for r in receipts if r is not None]
        self.assertEqual(len(winners), 1)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.redeem(winners[0]), range(16)))
        self.assertEqual(sum(results), 1)

    def test_invalid_requests_do_not_burn_valid_receipt(self):
        receipt = self.issue()
        self.assertFalse(self.redeem(receipt, visitor="b" * 32))
        self.assertFalse(self.redeem(receipt, item_kind="processor"))
        self.assertFalse(self.redeem(receipt, submitted=self.views))
        self.assertFalse(self.redeem(receipt, submitted=self.new_views[:-1]))
        self.assertFalse(self.redeem(receipt, submitted=self.new_views[1:] + ["c" * 64]))
        self.assertFalse(self.redeem("bad-token"))
        self.assertTrue(self.redeem(receipt, submitted=self.new_views[::-1]))

    def test_expiry_and_utc_boundary(self):
        receipt = self.issue()
        self.assertFalse(self.redeem(receipt, now=self.now + timedelta(minutes=30)))
        self.assertIsNone(self.issue(already_retried=True))
        late = self.now.replace(hour=23, minute=55)
        other = "b" * 32
        late_claim = self.ledger.reserve_original(visitor=other, now=late)
        self.assertIsNotNone(late_claim)
        receipt2 = self.issue(now=late, visitor=other, claim_id=late_claim)
        self.assertIsNotNone(receipt2)
        self.assertFalse(self.redeem(receipt2, visitor=other,
                                     now=late + timedelta(minutes=5)))
        self.assertIsNone(self.issue(now=late + timedelta(minutes=5)))

    def test_no_receipt_without_matching_original_claim(self):
        self.assertIsNone(self.issue(claim_id="invented-claim-000000"))
        self.assertIsNone(self.issue(visitor="b" * 32))
        other = "c" * 32
        processor_claim = self.ledger.reserve_original(visitor=other, now=self.now, mode="processor")
        self.assertIsNotNone(processor_claim)
        self.assertIsNone(self.issue(visitor=other, claim_id=processor_claim))
        self.assertIsNotNone(self.issue())

    def test_original_reservation_atomic_and_retry_does_not_increase_count(self):
        other = "d" * 32
        with ThreadPoolExecutor(max_workers=8) as pool:
            claims = list(pool.map(lambda _: self.ledger.reserve_original(visitor=other, now=self.now), range(16)))
        self.assertEqual(sum(c is not None for c in claims), 1)
        claim = next(c for c in claims if c is not None)
        receipt = self.issue(visitor=other, claim_id=claim)
        self.assertIsNotNone(receipt)
        self.assertTrue(self.redeem(receipt, visitor=other))
        self.assertEqual(self.ledger.usage(visitor=other, now=self.now), 1)
        self.assertIsNone(self.ledger.reserve_original(visitor=other, now=self.now))
        tomorrow = self.now + timedelta(days=1)
        self.assertIsNotNone(self.ledger.reserve_original(visitor=other, now=tomorrow))
        self.assertEqual(self.ledger.usage(visitor=other, now=tomorrow), 1)
        self.assertFalse(self.redeem(receipt, visitor=other, now=tomorrow))

    def test_receipt_not_stored_in_plaintext(self):
        receipt = self.issue()
        with sqlite3.connect(self.path) as db:
            rows = db.execute("SELECT * FROM corrections").fetchall()
        self.assertNotIn(receipt, repr(rows))
        self.assertNotEqual(upload_binding(self.key, b"x"),
                            upload_binding(b"j" * 32, b"x"))
        with self.assertRaises(ValueError):
            upload_binding(b"weak", b"x")


if __name__ == "__main__":
    unittest.main()
