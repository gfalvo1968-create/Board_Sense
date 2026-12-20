import unittest
from routes.case_reasoner import reconcile_case


class ReverseReview(unittest.TestCase):
    def setUp(self):
        self.front = dict(board_type="General PCB", object_gate=dict(mode="board"),
                          visual=dict(edge_row_review=True),
                          physical_fingerprint=dict(coverage="whole_or_large_view", geometry_quality="medium"),
                          connector_profile=dict(length_in_pitches=100,offset=.77))
        self.back = dict(object_gate=dict(mode="pcb_review",metrics=dict(possible_contact_row=True)),
                         connector_profile=dict(length_in_pitches=105,offset=.27),
                         grade="HIGH",score=15,pay_dirt_ready=True)
        for view in (self.front,self.back):
            view["frame_identity_gate"]=dict(status="SINGLE_BOARD_NOT_CONTRADICTED",block_analysis=False)

    def test_prompt_and_manual_only(self):
        for i,pair in enumerate(([self.back,self.front],[self.front,self.back]),1):
            gate=reconcile_case(pair)["same_board_verification"]
            self.assertEqual(gate["status"],"IDENTITY_UNCERTAIN")
            self.assertTrue(gate["block_reconciliation"])
            result=reconcile_case(pair,True)
            gate=result["same_board_verification"]
            self.assertEqual(gate["status"],"OPERATOR_CONFIRMED_SAME_BOARD")
            self.assertEqual(gate["reference_only_views"],[i])
            self.assertEqual((result["grade"],result["score"]),("MANUAL REVIEW",0))
            self.assertFalse(result["pay_dirt_ready"])
            self.assertIsNone(result["three_answers"]["economics"]["winner"])

    def test_reject_even_with_confirmation(self):
        for change in (dict(connector_profile=None),dict(connector_profile=self.front["connector_profile"]),
                       dict(connector_profile=dict(length_in_pitches=150,offset=.23)),
                       dict(object_gate=dict(mode="unknown")),dict(frame_identity_gate=dict(block_analysis=True))):
            gate=reconcile_case([self.front,dict(self.back,**change)],True)["same_board_verification"]
            self.assertTrue(gate["block_reconciliation"])
        self.assertTrue(reconcile_case([self.front,self.back,self.front],True)["same_board_verification"]["block_reconciliation"])
