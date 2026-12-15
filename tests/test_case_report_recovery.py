import unittest
from unittest.mock import patch
from uuid import uuid4

from routes import case_report_recovery as recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.key = recovery.parse_recovery_key("ab" * 32)
        self.token = "01" * 32
        self.args = {"key": self.key, "visitor_hash": "a" * 32,
                     "case_id": str(uuid4()), "digest": recovery.receipt_hash(self.token)}
        self.report = {"status": "success", "mode": "same_board_multi_photo",
                       "allowance_consumed": True, "photo_count": 6,
                       "views": [{"view_number": i + 1, "board_blueprint":
                                  {"image_url": "data:image/jpeg;base64,c3ludGhldGlj"}} for i in range(6)],
                       "combined": {"sample": "synthetic test report — Au?"}}

    def seal(self):
        return recovery.seal_report(self.report, **self.args)

    def test_round_trip_six_views(self):
        self.assertEqual(recovery.open_report(self.seal(), **self.args), self.report)

    def test_no_plaintext(self):
        sealed = self.seal()
        self.assertNotIn(b"synthetic test report", sealed)
        self.assertNotIn(self.token.encode(), sealed)
        self.assertNotIn(b"data:image", sealed)

    def test_fresh_nonce(self):
        self.assertNotEqual(self.seal(), self.seal())

    def test_wrong_visitor(self):
        with self.assertRaises(recovery.RecoveryCodecError):
            recovery.open_report(self.seal(), **{**self.args, "visitor_hash": "b" * 32})

    def test_wrong_receipt(self):
        with self.assertRaises(recovery.RecoveryCodecError):
            recovery.open_report(self.seal(), **{**self.args, "digest": recovery.receipt_hash("02" * 32)})

    def test_wrong_case(self):
        with self.assertRaises(recovery.RecoveryCodecError):
            recovery.open_report(self.seal(), **{**self.args, "case_id": str(uuid4())})

    def test_wrong_key(self):
        with self.assertRaises(recovery.RecoveryCodecError):
            recovery.open_report(self.seal(), **{**self.args, "key": b"X" * 32})

    def test_tamper(self):
        sealed = bytearray(self.seal())
        for index in (0, 4, 16, len(sealed) - 1):
            corrupt = bytearray(sealed)
            corrupt[index] ^= 1
            with self.subTest(index=index), self.assertRaises(recovery.RecoveryCodecError):
                recovery.open_report(bytes(corrupt), **self.args)

    def test_truncation(self):
        with self.assertRaises(recovery.RecoveryCodecError):
            recovery.open_report(self.seal()[:-1], **self.args)

    def test_only_completed(self):
        for change in ({"allowance_consumed": False}, {"mode": "multi_photo_identity_blocked"}, {"status": "error"}):
            with self.subTest(change=change), self.assertRaises(recovery.RecoveryCodecError):
                recovery.seal_report({**self.report, **change}, **self.args)

    def test_receipt_validation(self):
        for value in (None, "", "a" * 63, "z" * 64, "A" * 64, "0" * 65, "0" * 64 + "\n"):
            with self.subTest(value=value), self.assertRaises(recovery.RecoveryCodecError):
                recovery.receipt_hash(value)

    def test_bad_key_config(self):
        for value in (None, "", "ab" * 31, "AB" * 32, "zz" * 32):
            with self.subTest(value=value), self.assertRaises(recovery.RecoveryCodecError):
                recovery.parse_recovery_key(value)

    def test_size_limit(self):
        sealed = self.seal()
        with patch.object(recovery, "MAX_REPORT_BYTES", 20):
            with self.assertRaises(recovery.RecoveryCodecError):
                self.seal()
            with self.assertRaises(recovery.RecoveryCodecError):
                recovery.open_report(sealed, **self.args)

    def test_invalid_data(self):
        for invalid in (float("nan"), b"raw original bytes"):
            with self.subTest(invalid=invalid), self.assertRaises(recovery.RecoveryCodecError):
                recovery.seal_report({**self.report, "invalid": invalid}, **self.args)

    def test_missing_binding(self):
        for value in ("", "bad"):
            with self.subTest(value=value), self.assertRaises(recovery.RecoveryCodecError):
                recovery.seal_report(self.report, **{**self.args, "case_id": value})


if __name__ == "__main__":
    unittest.main()
