import unittest
from unittest.mock import patch, Mock

from routes import case_reservation_client as client
from routes.case_lifecycle import CaseLifecycle, CaseDenied


class RecoveryLifecycleBridgeTests(unittest.TestCase):
    def test_atomic_success_ends_reservation_without_legacy_completion(self):
        with patch.object(client, "reserve", return_value="case"), patch.object(client, "complete") as legacy, patch.object(client, "transition") as transition:
            recovery = Mock()
            recovery.complete.return_value = {"allowance_consumed": True}
            with CaseLifecycle(object(), "fingerprint") as lifecycle:
                result = lifecycle.complete_with_recovery(recovery, {"status": "success"})
                self.assertEqual(result, {"allowance_consumed": True})
                self.assertFalse(lifecycle.active)
                with self.assertRaises(CaseDenied):
                    lifecycle.complete_with_recovery(recovery, {})
            recovery.complete.assert_called_once_with("case", "fingerprint", {"status": "success"})
            legacy.assert_not_called()
            transition.assert_not_called()

    def test_failed_encrypted_write_rejects_reservation_without_legacy_completion(self):
        request = object()
        with patch.object(client, "reserve", return_value="case"), patch.object(client, "complete") as legacy, patch.object(client, "transition", return_value=True) as transition:
            recovery = Mock()
            recovery.complete.side_effect = client.ReservationUnavailable("test failure")
            with self.assertRaises(client.ReservationUnavailable):
                with CaseLifecycle(request, "fingerprint") as lifecycle:
                    lifecycle.complete_with_recovery(recovery, {"status": "success"})
            legacy.assert_not_called()
            transition.assert_called_once_with(request, "case", "fingerprint", "rejected")


if __name__ == "__main__":
    unittest.main()
