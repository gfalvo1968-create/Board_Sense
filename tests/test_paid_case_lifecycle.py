import unittest
from unittest.mock import patch
from types import SimpleNamespace
from routes import paid_case_lifecycle as lifecycle

class PaidCaseTests(unittest.TestCase):
    def setUp(self):
        self.request = SimpleNamespace(headers={"authorization": "Bearer " + "a"*30})
        self.intent = "11111111-1111-4111-8111-111111111111"

    def test_complete_and_cleanup(self):
        with patch.object(lifecycle, "call", side_effect=["reserved", "completed"]) as call:
            with lifecycle.PaidCaseReview(self.request, self.intent, "a"*64) as case:
                case.complete()
            self.assertEqual([c.args[-1] for c in call.call_args_list], ["reserve", "complete"])
        with patch.object(lifecycle, "call", side_effect=["reserved", "rejected"]) as call:
            with self.assertRaises(ValueError):
                with lifecycle.PaidCaseReview(self.request, self.intent, "a"*64):
                    raise ValueError("analysis failed")
            self.assertEqual([c.args[-1] for c in call.call_args_list], ["reserve", "reject"])

    def test_confirmation_and_no_duplicate(self):
        case_id = "22222222-2222-4222-8222-222222222222"
        with patch.object(lifecycle, "call") as call:
            with self.assertRaises(lifecycle.PaidCaseDenied):
                with lifecycle.PaidCaseReview(self.request, self.intent, "a"*64, case_id=case_id):
                    self.fail()
            call.assert_not_called()
        with patch.object(lifecycle, "call", side_effect=["reserved", "awaiting", "confirmed", "completed"]):
            with lifecycle.PaidCaseReview(self.request, self.intent, "a"*64) as case:
                self.assertEqual(case.pause(), case.case_id)
            with lifecycle.PaidCaseReview(self.request, self.intent, "a"*64, case_id=case.case_id, confirmed=True) as resumed:
                resumed.complete()

    def test_disabled_and_unverified(self):
        with patch.object(lifecycle, "enabled", return_value=False):
            with self.assertRaises(lifecycle.PaidCaseUnavailable):
                lifecycle.call(self.request, self.intent, self.intent, "a"*64, "reserve")
        with patch.object(lifecycle, "enabled", return_value=True), patch.dict("os.environ", {"BOARD_SENSE_PAID_LIFECYCLE_PILOT":"1", "BOARD_SENSE_PAID_BRIDGE_SECRET": "x"*40}):
            with self.assertRaises(lifecycle.PaidCaseDenied):
                lifecycle.call(SimpleNamespace(headers={}), self.intent, self.intent, "a"*64, "reserve")
