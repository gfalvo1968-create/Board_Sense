import unittest
from unittest.mock import patch
from routes import case_reservation_rpc as rpc

CASE = "12345678-1234-4234-8234-123456789abc"
FINGERPRINT = "a" * 64
VISITOR = "b" * 32


class ReservationAdapterTests(unittest.TestCase):
    def setUp(self):
        self.request = object()
        self.visitor = patch.object(rpc.gate, "_visitor_id", return_value=VISITOR)
        self.visitor.start()
        self.addCleanup(self.visitor.stop)

    def test_reserve(self):
        with patch.object(rpc, "_rpc", return_value=CASE) as call:
            self.assertEqual(rpc.reserve(self.request, FINGERPRINT, attempt_limit=3), CASE)
            call.assert_called_once_with("reserve_board_sense_case", {
                "p_visitor_hash": VISITOR, "p_photo_fingerprint": FINGERPRINT,
                "p_limit": rpc.gate.DAILY_FREE_BOARD_LIMIT, "p_attempt_limit": 3})

    def test_capacity_denied(self):
        with patch.object(rpc, "_rpc", return_value=None):
            self.assertIsNone(rpc.reserve(self.request, FINGERPRINT, attempt_limit=3))

    def test_invalid_reservation(self):
        with patch.object(rpc, "_rpc", return_value={"case_id": CASE}):
            with self.assertRaises(rpc.ReservationUnavailable):
                rpc.reserve(self.request, FINGERPRINT, attempt_limit=3)

    def test_confirmation_binding(self):
        with patch.object(rpc, "_rpc", return_value=True) as call:
            self.assertTrue(rpc.confirm(self.request, CASE, FINGERPRINT))
            call.assert_called_once_with("begin_board_sense_case_confirmation", {
                "p_case_id": CASE, "p_visitor_hash": VISITOR,
                "p_photo_fingerprint": FINGERPRINT})

    def test_invalid_boolean_response(self):
        with patch.object(rpc, "_rpc", return_value="false"):
            with self.assertRaises(rpc.ReservationUnavailable):
                rpc.complete(self.request, CASE, FINGERPRINT)

    def test_invalid_transition(self):
        with patch.object(rpc, "_rpc") as call:
            with self.assertRaises(ValueError):
                rpc.transition(self.request, CASE, FINGERPRINT, "completed")
            call.assert_not_called()

    def test_missing_backend(self):
        with patch.object(rpc.gate, "_supabase_ready", return_value=False):
            with patch.object(rpc.urlrequest, "urlopen") as call:
                with self.assertRaises(rpc.ReservationUnavailable):
                    rpc.confirm(self.request, CASE, FINGERPRINT)
                call.assert_not_called()

    def test_completion_binding(self):
        with patch.object(rpc, "_rpc", return_value=False) as call:
            self.assertFalse(rpc.complete(self.request, CASE, FINGERPRINT))
            call.assert_called_once_with("complete_board_sense_case", {
                "p_case_id": CASE, "p_visitor_hash": VISITOR,
                "p_photo_fingerprint": FINGERPRINT,
                "p_limit": rpc.gate.DAILY_FREE_BOARD_LIMIT})
