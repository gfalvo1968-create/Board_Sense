import unittest
from copy import deepcopy
from routes.case_reasoner import reconcile_case


def view(aspect):
    return dict(board_type="General PCB", score=0, confidence=45, grade="MANUAL REVIEW",
                grade_notes="Review", recommendation="Inspect", signals={},
                physical_fingerprint=dict(available=True, board_aspect=aspect),
                visual=dict(edge_row_review=True),
                reference_intelligence=dict(top_hypothesis={"type": "Possible expansion card"}))


class CardSubtypeReview(unittest.TestCase):
    def test_order_and_grade(self):
        for pair in ([view(3), view(3.1)], [view(3.1), view(3)]):
            baseline = deepcopy(pair)
            baseline[0]["visual"] = {}
            before = reconcile_case(baseline, True)
            result = reconcile_case(pair, True)
            self.assertEqual(result["three_answers"]["identity"]["subtype"], "Possible expansion card")
            self.assertTrue(result["equipment_subtype"]["inspection_only"])
            for key in ("board_type", "grade", "score", "confidence", "recovery_economics", "signals"):
                self.assertEqual(result[key], before[key])

    def test_single_cue_or_duplicate(self):
        for other in (view(3), dict(view(3.1), visual={}), dict(view(3.1), reference_intelligence={})):
            result = reconcile_case([view(3), other], True)
            self.assertNotEqual(result["equipment_subtype"]["subtype"], "Possible expansion card")

    def test_unconfirmed(self):
        result = reconcile_case([view(3), view(3.1)])
        self.assertEqual(result["status"], "case_identity_failed")
