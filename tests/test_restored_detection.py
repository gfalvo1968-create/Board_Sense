import unittest
from routes.component_discriminator import _nested_in_power_package
from routes.case_identity_gate import verify_same_board

class RestoredDetection(unittest.TestCase):
    def test_nested_color_is_not_independent_winding_evidence(self):
        package = dict(type="Large power package / module candidate", x=20, y=20, w=120, h=75)
        self.assertTrue(_nested_in_power_package((45,30,30,30),[package]))
        self.assertFalse(_nested_in_power_package((160,30,30,30),[package]))
        self.assertFalse(_nested_in_power_package((45,30,30,30),[]))

    def test_review_never_grades_even_if_confirmed(self):
        views = [{"object_gate":{"mode":m}} for m in ("board","pcb_review")]
        for confirmed in (False,True):
            result = verify_same_board(views, operator_confirmed=confirmed)
            self.assertTrue(result["block_reconciliation"])
            self.assertEqual(result["pcb_review_views"],[2])
