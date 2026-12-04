"""Verify duplicate preflight never spends a board allowance or runs recognition."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from PIL import Image
import main
from routes.free_usage_gate import GateDecision


def photo(color):
    stream = BytesIO()
    Image.new("RGB", (80, 80), color).save(stream, format="PNG")
    return stream.getvalue()


class DuplicatePreclaimTests(unittest.TestCase):
    def test_duplicate_bytes_under_different_names_do_not_claim(self):
        raw = photo("green")
        for confirm in ("false", "true"):
            with self.subTest(confirm=confirm), TemporaryDirectory() as directory, \
                 patch.object(main, "IMAGE_DIR", Path(directory)), \
                 patch.object(main, "_gate_or_block", return_value=None), \
                 patch.object(main, "_claim_or_block") as claim, \
                 patch.object(main, "analyze_board") as analyze, \
                 patch.object(main, "examine_photo_overlap") as overlap, \
                 TestClient(main.app) as client:
                response = client.post("/analyze-case", files=[
                    ("files", ("first.png", raw, "image/png")),
                    ("files", ("different-name.png", raw, "image/png")),
                    ("files", ("another.png", photo("blue"), "image/png")),
                ], data={"operator_same_board_confirmation": confirm})
                self.assertEqual(response.status_code, 200, response.text)
                data = response.json()
                self.assertIs(data["credit_consumed"], False)
                self.assertEqual(data["mode"], "multi_photo_identity_blocked")
                self.assertEqual(data["combined"]["grade"], "UNRESOLVED")
                self.assertEqual(data["combined"]["same_board_verification"]["status"], "DUPLICATE_PHOTOS_IN_CASE")
                self.assertEqual(data["photo_overlap_diagnostics"]["duplicate_photo_pairs"], [[1, 2]])
                self.assertEqual(data["views"], [])
                self.assertIn("no-store", response.headers["cache-control"])
                claim.assert_not_called()
                analyze.assert_not_called()
                overlap.assert_not_called()
                self.assertEqual(list(Path(directory).iterdir()), [])

    def test_distinct_uploads_still_reserve_before_recognition(self):
        usage = GateDecision(True, "private", 1, 1, 0, "2026-12-03", "recorded")
        events = []
        def claim(*args):
            events.append("claim")
            return usage, None
        def analyze(*args):
            events.append("analyze")
            return {"board_type": "General PCB", "confidence": 50, "grade": "LOW"}
        with TemporaryDirectory() as directory, \
             patch.object(main, "IMAGE_DIR", Path(directory)), \
             patch.object(main, "_gate_or_block", return_value=None), \
             patch.object(main, "_claim_or_block", side_effect=claim), \
             patch.object(main, "analyze_board", side_effect=analyze), \
             patch.object(main, "build_evidence_packet", return_value={}), \
             patch.object(main, "examine_photo_overlap", return_value={}), \
             patch.object(main, "reconcile_case", return_value={
                 "status": "case_identity_failed", "grade": "UNRESOLVED",
                 "same_board_verification": {"status": "IDENTITY_UNCERTAIN", "block_reconciliation": True}
             }), TestClient(main.app) as client:
            response = client.post("/analyze-case", files=[
                ("files", ("same.png", photo("green"), "image/png")),
                ("files", ("same.png", photo("blue"), "image/png")),
            ])
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(events, ["claim", "analyze", "analyze"])
            self.assertEqual(response.json()["free_usage"]["used_today"], 1)
            self.assertEqual(response.json()["mode"], "multi_photo_identity_blocked")
            self.assertEqual(list(Path(directory).iterdir()), [])
