import unittest
from unittest.mock import patch
from uuid import uuid4
from routes import case_reservation_client as client


class ReservationClientTests(unittest.TestCase):
    def setUp(self):
        self.case = str(uuid4())
        self.fingerprint = "a" * 64
        self.visitor = "b" * 32
        self.request = object()
        p = patch.object(client.gate, "_visitor_id", return_value=self.visitor)
        p.start()
        self.addCleanup(p.stop)

    def test_reserve_contract(self):
        with patch.object(client, "_rpc", return_value=self.case) as rpc:
            self.assertEqual(client.reserve(self.request, self.fingerprint, 3), self.case)
            rpc.assert_called_once_with("reserve_board_sense_case", {
                "p_visitor_hash": self.visitor,
                "p_photo_fingerprint": self.fingerprint,
                "p_limit": client.gate.DAILY_FREE_BOARD_LIMIT,
                "p_attempt_limit": 3})

    def test_denied_and_malformed_reservations(self):
        with patch.object(client, "_rpc", return_value=None):
            self.assertIsNone(client.reserve(self.request, self.fingerprint, 3))
        for value in ("invalid", True, {}, []):
            with patch.object(client, "_rpc", return_value=value):
                with self.assertRaises(client.ReservationUnavailable):
                    client.reserve(self.request, self.fingerprint, 3)

    def test_bound_operations(self):
        bound = {"p_case_id": self.case, "p_visitor_hash": self.visitor,
                 "p_photo_fingerprint": self.fingerprint}
        with patch.object(client, "_rpc", return_value=True) as rpc:
            self.assertTrue(client.confirm(self.request, self.case, self.fingerprint))
            rpc.assert_called_once_with("begin_board_sense_case_confirmation", bound)
            rpc.reset_mock()
            self.assertTrue(client.transition(self.request, self.case, self.fingerprint, "awaiting_confirmation"))
            rpc.assert_called_once_with("transition_board_sense_case", {**bound, "p_target": "awaiting_confirmation"})
            rpc.reset_mock()
            self.assertTrue(client.complete(self.request, self.case, self.fingerprint))
            rpc.assert_called_once_with("complete_board_sense_case", {**bound, "p_limit": client.gate.DAILY_FREE_BOARD_LIMIT})

    def test_invalid_transition_and_id(self):
        with patch.object(client, "_rpc") as rpc:
            with self.assertRaises(ValueError):
                client.transition(self.request, self.case, self.fingerprint, "completed")
            with self.assertRaises(ValueError):
                client.confirm(self.request, "invalid", self.fingerprint)
            rpc.assert_not_called()

    def test_boolean_response_strict(self):
        for value in (None, "true", 1, [], {}):
            with patch.object(client, "_rpc", return_value=value):
                with self.assertRaises(client.ReservationUnavailable):
                    client.complete(self.request, self.case, self.fingerprint)
        with patch.object(client, "_rpc", return_value=False):
            self.assertFalse(client.complete(self.request, self.case, self.fingerprint))

    def test_unconfigured_backend_fails_closed(self):
        with patch.object(client.gate, "_supabase_ready", return_value=False), patch.object(client.urlrequest, "urlopen") as call:
            with self.assertRaises(client.ReservationUnavailable):
                client.reserve(self.request, self.fingerprint, 3)
            call.assert_not_called()

    def test_network_failure_fails_closed(self):
        with patch.object(client.gate, "_supabase_ready", return_value=True), patch.dict(client.os.environ, {"BOARD_SENSE_VISITOR_SALT": "test-only", "SUPABASE_URL": "https://example.invalid"}), patch.object(client.urlrequest, "urlopen", side_effect=TimeoutError) as call:
            with self.assertRaises(client.ReservationUnavailable):
                client.reserve(self.request, self.fingerprint, 3)
            call.assert_called_once()

    def test_missing_explicit_url_fails_closed(self):
        with patch.object(client.gate, "_supabase_ready", return_value=True), patch.dict(client.os.environ, {"SUPABASE_URL": "", "BOARD_SENSE_VISITOR_SALT": "test-only"}), patch.object(client.urlrequest, "urlopen") as call:
            with self.assertRaises(client.ReservationUnavailable):
                client.reserve(self.request, self.fingerprint, 3)
            call.assert_not_called()
