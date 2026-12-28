import unittest
from copy import deepcopy
from itertools import permutations
from routes.case_reasoner import reconcile_case

def view(label, confidence, score, count, grade):
    return dict(board_type=label, confidence=confidence, score=score, grade=grade,
                signals=dict(large_ic_chips=count >= 2, ic_signal_confirmed=count >= 2,
                             component_ic_count=count, component_count=count,
                             component_density=.0024, dense_component_board=False),
                physical_fingerprint=dict(available=True, coverage="whole_or_large_view",
                    geometry_quality="good", board_aspect=1.5, hole_count=2,
                    landmark_count=20, rectangularity=.9, solidity=.9))

class LogicReviewSelectionTests(unittest.TestCase):
    def test_logic_review_survives_generic_votes_and_order(self):
        logic=view("Dense Logic / Controller Board",60,3,3,"MANUAL REVIEW")
        generic=view("General PCB",33,0,1,"LOW")
        for order in ([logic,generic,generic], [generic,logic,generic], [generic,generic,logic]):
            result=reconcile_case(deepcopy(order),operator_same_board_confirmation=True)
            self.assertEqual(result["board_type"],"Dense Logic / Controller Board")
            self.assertEqual(result["score"],3)
            self.assertEqual(result["grade"],"MANUAL REVIEW")
            self.assertFalse(result["pay_dirt_ready"])

    def test_duplicates_do_not_promote(self):
        logic=view("Dense Logic / Controller Board",60,3,3,"MANUAL REVIEW")
        result=reconcile_case([deepcopy(logic) for _ in range(6)],operator_same_board_confirmation=True)
        self.assertEqual(result["score"],3)
        self.assertFalse(result["pay_dirt_ready"])

    def test_weak_logic_does_not_override_generic(self):
        logic=view("Dense Logic / Controller Board",40,3,3,"MANUAL REVIEW")
        generic=view("General PCB",33,0,1,"LOW")
        result=reconcile_case([logic,generic,generic],operator_same_board_confirmation=True)
        self.assertEqual(result["board_type"],"General PCB")

    def test_identity_block_still_wins(self):
        logic=view("Dense Logic / Controller Board",60,3,3,"MANUAL REVIEW")
        logic["board_blueprint"]={"frame_identity_gate":{"block_analysis":True,"confidence":92}}
        result=reconcile_case([logic,view("General PCB",33,0,1,"LOW")],operator_same_board_confirmation=True)
        self.assertEqual(result["status"],"case_identity_failed")

if __name__=="__main__":
    unittest.main()
