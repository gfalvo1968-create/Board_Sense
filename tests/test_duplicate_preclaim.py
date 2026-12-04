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


class NearIdenticalJpegTests(unittest.TestCase):
    def test_recompression_but_not_shift_or_distinct_board(self):
        import cv2
        import numpy as np
        from routes.photo_overlap_diagnostics import near_identical_jpeg_pairs
        rng = np.random.default_rng(41)
        image = np.full((700, 1000, 3), 230, np.uint8)
        cv2.rectangle(image, (80, 60), (910, 640), (28, 47, 55), -1)
        for i in range(230):
            x, y = int(rng.integers(95, 895)), int(rng.integers(75, 625))
            color = tuple(int(v) for v in rng.integers(90, 230, size=3))
            cv2.rectangle(image, (x, y), (x+12, y+10), color, -1)
            cv2.putText(image, str(i), (x, y), cv2.FONT_HERSHEY_SIMPLEX, .24, (230, 230, 230), 1)
        changed = image.copy()
        cv2.rectangle(changed, (300, 200), (460, 360), (230, 50, 10), -1)
        with TemporaryDirectory() as directory:
            paths = [Path(directory) / f"{i}.jpg" for i in range(5)]
            for path, frame, quality in zip(paths, [image, image, np.roll(image, 8, axis=1), changed, np.full_like(image, 230)], [95, 80, 95, 95, 95]):
                self.assertTrue(cv2.imwrite(str(path), frame, [cv2.IMWRITE_JPEG_QUALITY, quality]))
            self.assertNotEqual(paths[0].read_bytes(), paths[1].read_bytes())
            self.assertEqual(near_identical_jpeg_pairs(paths), [[1, 2]])

    def test_staging_tester_similarity_hold_before_claim(self):
        from routes import recovered_live_inspection
        with TemporaryDirectory() as directory, \
             patch.object(main, "IMAGE_DIR", Path(directory)), \
             patch.object(main, "_gate_or_block", return_value=None), \
             patch.object(main, "_is_authorized_tester", return_value=True), \
             patch.object(recovered_live_inspection, "staging_enabled", return_value=True), \
             patch.object(main, "near_identical_jpeg_pairs", return_value=[[1, 2]]) as near, \
             patch.object(main, "_claim_or_block") as claim, \
             patch.object(main, "analyze_board") as analyze, TestClient(main.app) as client:
            response = client.post("/analyze-case", files=[
                ("files", ("a.png", photo("green"), "image/png")),
                ("files", ("b.png", photo("blue"), "image/png")),
            ])
            self.assertEqual(response.status_code, 200, response.text)
            data = response.json()
            self.assertFalse(data["credit_consumed"])
            self.assertEqual(data["photo_overlap_diagnostics"]["duplicate_photo_basis"], "near_identical_jpeg")
            self.assertEqual(data["views"], [])
            self.assertEqual(data["combined"]["grade"], "UNRESOLVED")
            near.assert_called_once()
            claim.assert_not_called()
            analyze.assert_not_called()
            self.assertEqual(list(Path(directory).iterdir()), [])
