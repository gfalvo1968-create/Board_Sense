import unittest
from routes.correction_policy import plan_correction, matches_correction


class CorrectionPolicyTests(unittest.TestCase):
    def setUp(self):
        self.digests = [format(i, '064x') for i in range(1, 7)]
        self.identity = {"status": "NON_BOARD_VIEW_REQUIRES_RETAKE",
                         "block_reconciliation": True,
                         "unsupported_views": [{"view": 5, "mode": "unknown"},
                                               {"view": 6, "mode": "unknown"}]}
        self.modes = ["board"] * 4 + ["unknown"] * 2
        self.new = [format(i, '064x') for i in range(7, 9)]

    def plan(self, **kwargs):
        data = dict(identity=self.identity, view_digests=self.digests, view_modes=self.modes)
        data.update(kwargs)
        return plan_correction(**data)

    def test_two_flagged_views_can_be_replaced_and_reordered(self):
        plan = self.plan()
        self.assertIsNotNone(plan)
        self.assertTrue(matches_correction(plan, self.new + self.digests[:4][::-1]))
        self.assertFalse(matches_correction(plan, self.digests))
        self.assertFalse(matches_correction(plan, self.digests[:5] + self.new[:1]))
        self.assertFalse(matches_correction(plan, self.digests[:3] + self.new + self.new[:1]))
        self.assertFalse(matches_correction(plan, self.digests[:3] + self.new))
        self.assertFalse(matches_correction(plan, self.digests[:4] + self.new + self.digests[4:]))

    def test_only_initial_unknown_view_hold_qualifies(self):
        self.assertIsNone(self.plan(already_retried=True))
        for status in ("MULTIPLE_BOARDS_DETECTED", "MULTIPLE_BOARDS_IN_FRAME_SUSPECTED",
                       "IDENTITY_UNCERTAIN", "DUPLICATE_PHOTOS_IN_CASE",
                       "OPERATOR_CONFIRMED_SAME_BOARD"):
            self.assertIsNone(self.plan(identity=dict(self.identity, status=status)))
        self.assertIsNone(self.plan(identity=dict(self.identity, block_reconciliation=False)))
        self.assertIsNone(self.plan(view_modes=["board", "pcb_review", "board", "board", "unknown", "unknown"]))

    def test_reject_malformed_or_unbounded_requests(self):
        for rows in ([], [{"view": True, "mode": "unknown"}],
                     [{"view": 7, "mode": "unknown"}],
                     [{"view": 5, "mode": "component"}],
                     [{"view": 5, "mode": "unknown"}] * 2,
                     [{"view": i, "mode": "unknown"} for i in (4, 5, 6)]):
            self.assertIsNone(self.plan(identity=dict(self.identity, unsupported_views=rows)))
        self.assertIsNone(self.plan(view_digests=self.digests[:5] + self.digests[:1]))
        self.assertIsNone(self.plan(view_digests=["invalid"] * 6))
        self.assertIsNone(self.plan(view_digests=self.digests[:2], view_modes=["board","unknown"]))
