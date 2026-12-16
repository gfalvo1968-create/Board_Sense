"""Offline recovery-only verifier regressions: no external network or live writes."""
import base64
import copy
from io import BytesIO
import json
import os
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from routes import case_recovery_route as route
from routes import case_report_recovery as codec
from routes import case_report_recovery_client as bridge
from routes import case_reservation_client as db
from routes.upload_security import UploadBodyLimitMiddleware, PrivateResponseNoStoreMiddleware
from scripts import verify_staging_report_recovery as harness


RECEIPT = "ab" * 32
VISITOR = "cd" * 16
USAGE = harness.Allowance(VISITOR, "2026-12-16", 2, 1, 0)


def make_six_preview_fixture():
    views = []
    for i, count in enumerate(harness.MARKER_COUNTS, 1):
        pic = BytesIO()
        Image.new("RGB", (900, 1200), (i * 25, 50, 100)).save(pic, format="JPEG")
        reference = i in (3, 6)
        views.append({"view_number": i, "board": f"Photo {i}", "board_blueprint": {
            "available": not reference,
            "delivery_mode": "inline_reference_no_store" if reference else "inline_no_store",
            "marker_count": count,
            "board_region_guard": {"active": True},
            "component_index": [{"number": j, "box": {"x": 20, "y": 20, "w": 20, "h": 20}}
                                for j in range(1, count + 1)],
            "coordinate_space": {"kind": "source_image_pixels", "width": 1200, "height": 1600,
                                 "preview_width": 900, "preview_height": 1200},
            "image_url": "data:image/jpeg;base64," + base64.b64encode(pic.getvalue()).decode("ascii"),
        }})
    return bridge.prepare_customer_report({"status": "success", "mode": "same_board_multi_photo",
                                           "photo_count": 6, "views": views,
                                           "combined": {"view_number": 1,
                                                        "same_board_verification": {"block_reconciliation": False}}})


class FixtureHTTP:
    """Exercise the real FastAPI recovery route and response parsing in process."""
    def __init__(self, client, usage=USAGE):
        self.client = client
        self.usage = usage
        self.events = []

    def allowance(self):
        self.events.append("GET /free-usage fixture")
        return self.usage

    def recover(self, receipt):
        self.events.append("POST /recover-case")
        response = self.client.post("/recover-case", json={"receipt": receipt})
        return harness.Response(response.status_code, response.headers, response.content)


class HarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = make_six_preview_fixture()
        cls.expected = harness.report_sha256(cls.report)

    def fake_http(self, response=None):
        client = Mock(spec=["allowance", "recover"])
        client.allowance.return_value = USAGE
        client.recover.return_value = response or harness.Response(
            200, {"cache-control": "private, no-store"}, json.dumps(self.report).encode())
        return client

    def test_real_route_two_exact_reads_never_complete_or_analyze(self):
        app = FastAPI()
        app.add_middleware(UploadBodyLimitMiddleware)
        app.add_middleware(PrivateResponseNoStoreMiddleware)
        app.include_router(route.router)
        case = str(uuid4())
        sealed = codec.seal_report(self.report, key=codec.parse_recovery_key("42" * 32),
                                   visitor_hash=VISITOR, case_id=case, digest=codec.receipt_hash(RECEIPT))
        with patch.dict(os.environ, {"BOARD_SENSE_REPORT_RECOVERY": "1",
                                     "BOARD_SENSE_CASE_RESERVATIONS": "1",
                                     "BOARD_SENSE_REPORT_RECOVERY_KEY": "42" * 32}), \
             patch.object(bridge.gate, "_visitor_id", return_value=VISITOR), \
             patch.object(db, "_rpc", return_value=[{"admitted": True, "case_id": case,
                                                     "sealed_report": "\\x" + sealed.hex()}]) as rpc, \
             TestClient(app) as client:
            http_client = FixtureHTTP(client)
            result = harness.verify_existing_report(http_client, RECEIPT, self.expected, VISITOR)
        self.assertEqual(result["result"], "exact_recovery")
        self.assertEqual(result["recoveries"], 2)
        self.assertEqual(result["preview_count"], 6)
        self.assertEqual(result["marker_counts"], list(harness.MARKER_COUNTS))
        self.assertEqual(result["used_before"], result["used_after"])
        self.assertEqual(http_client.events, ["GET /free-usage fixture", "POST /recover-case",
                                              "POST /recover-case", "GET /free-usage fixture"])
        self.assertEqual(rpc.call_count, 2)
        for call in rpc.call_args_list:
            self.assertEqual(call.args[0], "read_board_sense_recovery_report_limited")
            self.assertEqual(call.args[1], {"p_visitor_hash": VISITOR,
                                           "p_receipt_hash": codec.receipt_hash(RECEIPT)})
            self.assertNotIn("p_limit", call.args[1])

    def test_original_regression_coordinates_do_not_shadow_transport(self):
        client = self.fake_http()
        result = harness.verify_existing_report(client, RECEIPT, self.expected, VISITOR)
        self.assertEqual(result["report_sha256"], self.expected)
        self.assertEqual(client.recover.call_count, 2)
        self.assertEqual(client.allowance.call_count, 2)

    def test_wrong_digest_does_not_create_a_new_baseline(self):
        client = self.fake_http()
        with self.assertRaises(harness.EvidenceMismatch):
            harness.verify_existing_report(client, RECEIPT, "0" * 64, VISITOR)
        self.assertEqual(client.recover.call_count, 1)
        self.assertEqual(client.allowance.call_count, 2)

    def test_application_status_different_from_harness_and_transport_failure(self):
        for status in (404, 429, 503):
            with self.subTest(status=status):
                client = self.fake_http(harness.Response(status, {"cache-control": "no-store"}, b"{}"))
                with self.assertRaisesRegex(harness.EndpointFailure, f"HTTP {status}"):
                    harness.verify_existing_report(client, RECEIPT, self.expected, VISITOR)
                self.assertEqual(client.allowance.call_count, 2)
        client = self.fake_http()
        client.recover.side_effect = harness.TransportFailure("test transport")
        with self.assertRaises(harness.TransportFailure):
            harness.verify_existing_report(client, RECEIPT, self.expected, VISITOR)
        self.assertEqual(client.allowance.call_count, 2)

    def test_changed_snapshot_and_cross_visitor_do_not_pass(self):
        client = self.fake_http()
        client.allowance.side_effect = [USAGE, harness.Allowance(VISITOR, USAGE.day_utc, 3, 1, 0)]
        with self.assertRaisesRegex(harness.EvidenceMismatch, "snapshot changed"):
            harness.verify_existing_report(client, RECEIPT, self.expected, VISITOR)
        client = self.fake_http()
        with self.assertRaisesRegex(harness.EvidenceMismatch, "visitor"):
            harness.verify_existing_report(client, RECEIPT, self.expected, "ef" * 16)
        client.recover.assert_not_called()

    def test_malformed_reference_and_missing_receipt_never_pass(self):
        bad = copy.deepcopy(self.report)
        bad["views"][2]["board_blueprint"]["component_index"].append({"number": 1})
        client = self.fake_http(harness.Response(200, {"cache-control": "no-store"}, json.dumps(bad).encode()))
        with self.assertRaises(harness.EvidenceMismatch):
            harness.verify_existing_report(client, RECEIPT, harness.report_sha256(bad), VISITOR)
        self.assertEqual(client.allowance.call_count, 2)
        client = self.fake_http()
        with self.assertRaisesRegex(harness.CheckFailure, "Original"):
            harness.verify_existing_report(client, "", self.expected, VISITOR)
        client.allowance.assert_not_called()
        client.recover.assert_not_called()

    def test_live_probe_not_mislabelled_and_transport_denies_non_recovery_routes(self):
        client = self.fake_http()
        client.recover.side_effect = [harness.Response(400, {"cache-control": "no-store"}, b"{}"),
                                      harness.Response(404, {"cache-control": "no-store"}, b"{}")]
        result = harness.probe_only(client)
        self.assertEqual(result["result"], "negative_live_probes_only")
        self.assertEqual(result["used_before"], result["used_after"])
        self.assertNotIn("report_sha256", result)
        with patch.object(harness.subprocess, "run") as run:
            with self.assertRaises(harness.CheckFailure):
                harness.StagingRecoveryHTTP()._request("POST", "/analyze-case", receipt=RECEIPT)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
