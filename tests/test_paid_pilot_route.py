"""Offline endpoint checks. All paid calls and image analysis are mocked."""
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from fastapi.testclient import TestClient
import main
from routes import paid_case_lifecycle as lifecycle
from routes.paid_report_recovery import PaidReportSession

INTENT = "11111111-1111-4111-8111-111111111111"
CASE = "22222222-2222-4222-8222-222222222222"
HEADERS = {"Authorization": "Bearer " + "a"*30,
           "X-Board-Sense-Paid-Intent": INTENT,
           "X-Board-Sense-Paid-Request-Id": CASE,
           "X-Board-Sense-Recovery-Receipt": "ab"*32}
ENV = {"BOARD_SENSE_ENV": "staging", "RAILWAY_ENVIRONMENT_NAME": "staging",
       "BOARD_SENSE_PAID_REVIEW": "1", "BOARD_SENSE_PAID_LIFECYCLE_PILOT": "1",
       "BOARD_SENSE_PAID_RECOVERY_PILOT": "1", "BOARD_SENSE_REPORT_RECOVERY_KEY": "ab"*32}


def photos():
    result = []
    for i in range(2):
        buf = io.BytesIO()
        Image.new("RGB", (32, 32), (40+i*120, 60, 80)).save(buf, format="PNG")
        result.append(("files", (f"view{i}.png", buf.getvalue(), "image/png")))
    return result


class PaidRouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enter = []
        for p in [
            patch.dict(os.environ, ENV),
            patch.object(main, "IMAGE_DIR", Path(self.tmp.name)),
            patch.object(main, "analyze_board", return_value={"grade": "MEDIUM"}),
            patch.object(main, "build_evidence_packet", return_value={}),
            patch.object(main, "reconcile_case", return_value={"status": "success"}),
            patch("routes.photo_overlap_diagnostics.exact_duplicate_pairs", return_value=[]),
            patch("routes.photo_overlap_diagnostics.near_identical_jpeg_pairs", return_value=[]),
            patch.object(PaidReportSession, "finish", lambda self, payload: dict(payload, allowance_consumed=True)),
            patch.object(PaidReportSession, "recover", return_value={"recovered": True}),
        ]:
            self.enter.append(p.start())
            self.addCleanup(p.stop)
        self.client = TestClient(main.app)

    def post(self, path="/pilot/paid/analyze-case", headers=None, data=None):
        return self.client.post(path, headers=HEADERS if headers is None else headers,
                                files=photos(), data=data or {})

    def test_complete_uses_paid_reservation_only(self):
        with patch.object(lifecycle, "call", return_value="reserved") as call, \
             patch.object(main, "_gate_or_block", side_effect=AssertionError("free gate used")):
            result = self.post()
        self.assertEqual(result.status_code, 200, result.text)
        self.assertTrue(result.json()["allowance_consumed"])
        self.assertEqual(call.call_args.args[-1], "reserve")
        self.assertEqual(call.call_count, 1)

    def test_disabled_in_production(self):
        with patch.dict(os.environ, {"RAILWAY_ENVIRONMENT_NAME": "production"}), \
             patch.object(lifecycle, "call") as call:
            self.assertEqual(self.post().status_code, 404)
            call.assert_not_called()

    def test_missing_and_duplicate_headers_denied(self):
        with patch.object(lifecycle, "call") as call:
            self.assertEqual(self.post(headers={}).status_code, 400)
            headers = list(HEADERS.items()) + [("X-Board-Sense-Paid-Intent", INTENT)]
            self.assertEqual(self.post(headers=headers).status_code, 400)
            call.assert_not_called()

    def test_denied_before_analysis(self):
        with patch.object(lifecycle, "call", side_effect=lifecycle.PaidCaseDenied("denied")), \
             patch.object(main, "analyze_board") as analyze:
            self.assertEqual(self.post().status_code, 403)
            analyze.assert_not_called()

    def test_confirmation_binding(self):
        self.assertEqual(self.post(data={"operator_same_board_confirmation": "true"}).status_code, 400)
        with patch.object(lifecycle, "call", return_value="confirmed") as call:
            result = self.post(data={"operator_same_board_confirmation": "true", "case_id": CASE})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(call.call_args.args[-1], "confirm")

    def test_recovery_never_analyzes_or_reserves(self):
        with patch.object(lifecycle, "call") as call, patch.object(main, "analyze_board") as analyze:
            result = self.post("/pilot/paid/recover-case")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertTrue(result.json()["recovered"])
        call.assert_not_called()
        analyze.assert_not_called()

    def test_failed_analysis_releases_hold(self):
        with patch.object(lifecycle, "call", side_effect=["reserved", "rejected"]) as call, \
             patch.object(main, "analyze_board", side_effect=RuntimeError("test")):
            with self.assertRaises(RuntimeError):
                self.post()
        self.assertEqual([c.args[-1] for c in call.call_args_list], ["reserve", "reject"])
