import hashlib
import tempfile
import unittest
from pathlib import Path

from routes.case_binding import case_fingerprint


class CaseBindingTests(unittest.TestCase):
    def test_order_independent_but_content_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b, c = [Path(tmp) / n for n in ("a", "b", "c")]
            a.write_bytes(b"first photo")
            b.write_bytes(b"second photo")
            c.write_bytes(b"other photo")
            self.assertEqual(case_fingerprint([a,b]), case_fingerprint([b,a]))
            self.assertNotEqual(case_fingerprint([a,b]), case_fingerprint([a,c]))
            self.assertNotEqual(case_fingerprint([a,b]), case_fingerprint([a,b,b]))

    def test_renaming_does_not_change_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b, c = [Path(tmp) / n for n in ("a", "b", "c")]
            a.write_bytes(b"first")
            b.write_bytes(b"second")
            c.write_bytes(b"first")
            self.assertEqual(case_fingerprint([a,b]), case_fingerprint([c,b]))

    def test_invalid_view_count(self):
        for paths in ([], ["a"], ["a"] * 7):
            with self.assertRaises(ValueError):
                case_fingerprint(paths)
