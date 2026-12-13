import unittest
from unittest.mock import patch
from routes.case_identity_gate import verify_same_board

def view():
    return {"board_type": "Dense Logic", "confidence": 82,
            "physical_fingerprint": {"coverage": "whole_or_large_view", "geometry_quality": "good"}}

class IdentitySafety(unittest.TestCase):
    @patch("routes.case_identity_gate.fingerprint_conflict", return_value={"conflict": False})
    def test_compatible_geometry_not_identity(self, compare):
        result = verify_same_board([view() for _ in range(6)])
        self.assertEqual(result["status"], "IDENTITY_UNCERTAIN")
        self.assertTrue(result["block_reconciliation"])
        self.assertIsNone(result["same_board"])

    @patch("routes.case_identity_gate.fingerprint_conflict", return_value=None)
    def test_missing_evidence_blocks(self, compare):
        self.assertTrue(verify_same_board([view(), view()])["block_reconciliation"])

    def test_confirmation_cannot_override_frame_block(self):
        a = view()
        a["frame_identity_gate"] = {"block_analysis": True, "confidence": 90}
        result = verify_same_board([a, view()], operator_confirmed=True)
        self.assertTrue(result["block_reconciliation"])
        self.assertEqual(result["status"], "MULTIPLE_BOARDS_IN_FRAME_SUSPECTED")

    @patch("routes.case_identity_gate.fingerprint_conflict", return_value={"conflict": False})
    def test_confirmation_is_explicit_not_ai_verified(self, compare):
        result = verify_same_board([view(), view()], operator_confirmed=True)
        self.assertEqual(result["status"], "OPERATOR_CONFIRMED_SAME_BOARD")
        self.assertTrue(result["operator_confirmed"])

if __name__ == "__main__":
    unittest.main()
