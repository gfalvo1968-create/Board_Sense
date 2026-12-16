import base64
from io import BytesIO
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock
from uuid import uuid4

from PIL import Image
from routes import case_report_recovery as codec
from routes import case_report_recovery_client as bridge
from routes import case_reservation_client as db


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "BOARD_SENSE_REPORT_RECOVERY": "1",
            "BOARD_SENSE_CASE_RESERVATIONS": "1",
            "BOARD_SENSE_REPORT_RECOVERY_KEY": "ab" * 32,
            "BOARD_SENSE_VISITOR_SALT": "synthetic-salt",
        }, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.request = SimpleNamespace(client=SimpleNamespace(host="192.0.2.1"), headers={})
        self.receipt = "01" * 32
        self.case = str(uuid4())
        self.fp = "a" * 64
        self.visitor = bridge.gate._visitor_id(self.request)
        pic = BytesIO()
        Image.new("RGB", (12, 8), "green").save(pic, format="JPEG")
        preview = "data:image/jpeg;base64," + base64.b64encode(pic.getvalue()).decode("ascii")
        self.payload = {
            "status": "success", "mode": "same_board_multi_photo", "photo_count": 6,
            "views": [{
                "view_number": i, "board": f"private_file_{i}.jpg",
                "board_blueprint": {"available": True, "delivery_mode": "inline_no_store",
                    "image_url": preview, "coordinate_space": {"preview_width": 12, "preview_height": 8},
                    "component_index": []},
            } for i in range(1, 7)],
            "combined": {"view_number": 2, "board": "private_file_2.jpg",
                         "same_board_verification": {"block_reconciliation": False}},
        }

    def session(self):
        return bridge.RecoverySession(self.request, self.receipt)

    def test_flag_off(self):
        with patch.dict(os.environ, {"BOARD_SENSE_REPORT_RECOVERY": "0"}), patch.object(db, "_rpc") as rpc:
            self.assertFalse(bridge.enabled())
            with self.assertRaises(db.ReservationUnavailable):
                self.session()
            rpc.assert_not_called()

    def test_reservations_disabled(self):
        with patch.dict(os.environ, {"BOARD_SENSE_CASE_RESERVATIONS": "0"}):
            with self.assertRaises(db.ReservationUnavailable):
                self.session()

    def test_missing_key(self):
        with patch.dict(os.environ, {"BOARD_SENSE_REPORT_RECOVERY_KEY": ""}):
            with self.assertRaises(db.ReservationUnavailable):
                self.session()

    def test_invalid_receipt(self):
        with patch.object(db, "_rpc") as rpc:
            with self.assertRaises(codec.RecoveryCodecError):
                bridge.RecoverySession(self.request, "bad")
            rpc.assert_not_called()

    def test_ready_requires_exact_bool(self):
        with patch.object(db, "_rpc", return_value=True):
            self.session().require_ready()
        for value in (False, None, "true", [True]):
            with self.subTest(value=value), patch.object(db, "_rpc", return_value=value):
                with self.assertRaises(db.ReservationUnavailable):
                    self.session().require_ready()

    def test_complete_encrypted_and_exact_recovery(self):
        with patch.object(db, "_rpc", return_value=True) as rpc:
            report = self.session().complete(self.case, self.fp, self.payload)
        name, params = rpc.call_args.args
        self.assertEqual(name, "complete_board_sense_case_with_report")
        self.assertEqual(report["views"][0]["board"], "Photo 1")
        self.assertEqual(report["combined"]["board"], "Photo 2")
        self.assertEqual(self.payload["views"][0]["board"], "private_file_1.jpg")
        self.assertTrue(report["allowance_consumed"])
        self.assertEqual(params["p_receipt_hash"], codec.receipt_hash(self.receipt))
        self.assertEqual(params["p_visitor_hash"], self.visitor)
        self.assertEqual(params["p_photo_fingerprint"], self.fp)
        self.assertNotIn(self.receipt, str(params))
        self.assertNotIn("private_file", str(params))
        self.assertNotIn("data:image", str(params))
        self.assertEqual(len(report["views"]), 6)
        with patch.object(db, "_rpc", return_value=[{
            "admitted": True, "case_id": self.case, "sealed_report": params["p_sealed_report"],
        }]) as read:
            recovered = self.session().read_internal()
        self.assertEqual(recovered, report)
        self.assertEqual(read.call_args.args[0], "read_board_sense_recovery_report_limited")
        self.assertEqual(read.call_args.kwargs["max_response_bytes"], bridge.MAX_RPC_RESPONSE_BYTES)
        self.assertNotIn("p_limit", read.call_args.args[1])

    def test_completion_denied_never_falls_back(self):
        for answer in (False, None, "true"):
            with self.subTest(answer=answer), patch.object(db, "_rpc", return_value=answer) as rpc:
                with self.assertRaises(db.ReservationUnavailable):
                    self.session().complete(self.case, self.fp, self.payload)
                self.assertEqual(rpc.call_count, 1)
                self.assertEqual(rpc.call_args.args[0], "complete_board_sense_case_with_report")

    def test_invalid_payload_never_calls_accounting(self):
        for key, value in (("raw_image", "secret"), ("file_path", "/private/image.jpg"),
                           ("recovery_token", "secret"), ("other", "data:image/jpeg;base64,abc"),
                           ("blob", b"original photo")):
            with self.subTest(key=key):
                self.payload["views"][0][key] = value
                with patch.object(db, "_rpc") as rpc:
                    with self.assertRaises(codec.RecoveryCodecError):
                        self.session().complete(self.case, self.fp, self.payload)
                    rpc.assert_not_called()
                del self.payload["views"][0][key]

    def test_unapproved_blueprint(self):
        preview = self.payload["views"][0]["board_blueprint"]
        for bad in ("https://example.invalid/photo.jpg", "data:image/png;base64,abc",
                    "data:image/jpeg;base64,abc"):
            with self.subTest(bad=bad), patch.object(db, "_rpc") as rpc:
                preview["image_url"] = bad
                with self.assertRaises(codec.RecoveryCodecError):
                    self.session().complete(self.case, self.fp, self.payload)
                rpc.assert_not_called()

    def test_preview_wrong_dimensions(self):
        self.payload["views"][0]["board_blueprint"]["coordinate_space"]["preview_width"] = 13
        with self.assertRaises(codec.RecoveryCodecError):
            bridge.prepare_customer_report(self.payload)

    def test_unmarked_reference_round_trip(self):
        bp = self.payload["views"][2]["board_blueprint"]
        bp.update(available=False, delivery_mode="inline_reference_no_store",
                  marker_count=0, board_region_guard={"active": True},
                  coordinate_space={"kind": "source_image_pixels", "width": 12, "height": 8,
                                    "preview_width": 12, "preview_height": 8})
        with patch.object(db, "_rpc", return_value=True) as rpc:
            report = self.session().complete(self.case, self.fp, self.payload)
            sealed = rpc.call_args.args[1]["p_sealed_report"]
        with patch.object(db, "_rpc", return_value=[{"admitted": True, "case_id": self.case,
                                                    "sealed_report": sealed}]):
            self.assertEqual(self.session().read_internal(), report)
        self.assertFalse(report["views"][2]["board_blueprint"]["available"])
        self.assertEqual(report["views"][2]["board_blueprint"]["component_index"], [])

    def test_reference_rejects_markers_wrong_dimensions_and_unapproved_mode(self):
        bp = self.payload["views"][2]["board_blueprint"]
        bp.update(available=False, delivery_mode="inline_reference_no_store",
                  marker_count=0, board_region_guard={"active": True},
                  coordinate_space={"kind": "source_image_pixels", "width": 12, "height": 8,
                                    "preview_width": 12, "preview_height": 8})
        for key, bad in (("component_index", [{"number": 1}]), ("marker_count", 1),
                         ("available", True), ("delivery_mode", "inline_no_store"),
                         ("board_region_guard", {"active": False}),
                         ("coordinate_space", {"kind": "source_image_pixels", "width": 8, "height": 12,
                                               "preview_width": 12, "preview_height": 8})):
            with self.subTest(key=key):
                original = bp[key]
                bp[key] = bad
                with self.assertRaises(codec.RecoveryCodecError):
                    bridge.prepare_customer_report(self.payload)
                bp[key] = original

    def test_identity_blocked_and_view_count(self):
        self.payload["combined"]["same_board_verification"]["block_reconciliation"] = True
        with self.assertRaises(codec.RecoveryCodecError):
            bridge.prepare_customer_report(self.payload)
        self.payload["combined"]["same_board_verification"]["block_reconciliation"] = False
        self.payload["photo_count"] = 5
        with self.assertRaises(codec.RecoveryCodecError):
            bridge.prepare_customer_report(self.payload)

    def test_no_recovery_row(self):
        with patch.object(db, "_rpc", return_value=[{"admitted": True, "case_id": None, "sealed_report": None}]) as rpc:
            self.assertIsNone(self.session().read_internal())
            self.assertEqual(rpc.call_count, 1)

    def test_bad_read_response(self):
        for row in (None, [], {}, [{"admitted": True,"case_id": self.case, "sealed_report": "\\x00"}],
                    [{"admitted": True,"case_id": self.case, "sealed_report": "\\xABC"}],
                    [{"admitted": True,"case_id": "invalid", "sealed_report": "\\x00"}]):
            with self.subTest(row=row), patch.object(db, "_rpc", return_value=row):
                with self.assertRaises(db.ReservationUnavailable):
                    self.session().read_internal()

    def test_read_wrong_receipt(self):
        report = bridge.prepare_customer_report(self.payload)
        ciphertext = codec.seal_report(report, key=codec.parse_recovery_key("ab" * 32),
            visitor_hash=self.visitor, case_id=self.case, digest=codec.receipt_hash("02" * 32))
        with patch.object(db, "_rpc", return_value=[{"admitted": True,"case_id": self.case, "sealed_report": "\\x" + ciphertext.hex()}]):
            with self.assertRaises(db.ReservationUnavailable):
                self.session().read_internal()

    def test_read_wrong_visitor(self):
        report = bridge.prepare_customer_report(self.payload)
        ciphertext = codec.seal_report(report, key=codec.parse_recovery_key("ab" * 32),
            visitor_hash="b" * 32, case_id=self.case, digest=codec.receipt_hash(self.receipt))
        with patch.object(db, "_rpc", return_value=[{"admitted": True,"case_id": self.case, "sealed_report": "\\x" + ciphertext.hex()}]):
            with self.assertRaises(db.ReservationUnavailable):
                self.session().read_internal()

    def test_rate_limit_never_falls_back(self):
        with patch.object(db, "_rpc", return_value=[{"admitted": False, "case_id": None, "sealed_report": None}]) as rpc:
            with self.assertRaises(bridge.RecoveryRateLimited):
                self.session().read_internal()
            self.assertEqual(rpc.call_count, 1)
            self.assertEqual(rpc.call_args.args[0], "read_board_sense_recovery_report_limited")

    def test_malformed_denied_row_cannot_reveal_report(self):
        for row in ({"admitted": False,"case_id": self.case,"sealed_report": "secret"},
                    {"admitted": "true","case_id": None,"sealed_report": None}):
            with patch.object(db, "_rpc", return_value=[row]) as rpc:
                with self.assertRaises(db.ReservationUnavailable):
                    self.session().read_internal()
                self.assertEqual(rpc.call_count, 1)

    def test_report_transfer_timeout_is_bounded_and_only_for_protected_rpcs(self):
        mock = MagicMock()
        mock.__enter__.return_value.read.return_value = b"true"
        with patch.object(db.gate, "_supabase_ready", return_value=True), patch.dict(os.environ, {"SUPABASE_URL": "https://test.invalid"}), patch.object(db.urlrequest, "urlopen", return_value=mock) as open_url:
            for name, expected in (("complete_board_sense_case_with_report", 25),
                                   ("read_board_sense_recovery_report_limited", 25),
                                   ("reserve_board_sense_case", 5),
                                   ("board_sense_recovery_ready", 5)):
                with self.subTest(name=name):
                    self.assertIs(db._rpc(name, {}), True)
                    self.assertEqual(open_url.call_args.kwargs["timeout"], expected)

    def test_rpc_response_cap(self):
        # No actual network request; verify bounded read is enforced.
        mock = MagicMock()
        mock.__enter__.return_value.read.return_value = b"x" * 6
        with patch.object(db.gate, "_supabase_ready", return_value=True), patch.dict(os.environ, {"SUPABASE_URL": "https://test.invalid"}), patch.object(db.urlrequest, "urlopen", return_value=mock):
            with self.assertRaises(db.ReservationUnavailable):
                db._rpc("read_board_sense_recovery_report", {}, max_response_bytes=5)
            mock.__enter__.return_value.read.assert_called_once_with(6)


if __name__ == "__main__":
    unittest.main()
