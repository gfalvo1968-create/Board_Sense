import unittest
from routes.population_review import population_review


class PopulationReviewTests(unittest.TestCase):
    def test_inspection_summary(self):
        p = {"count": 3, "density": .0024, "dense": False}
        d = {"mask_coverage_pct": 28.9, "edge_geometry_candidates": 64,
             "outside_board": 17, "body_rejected": 36, "pin_rejected": 8,
             "face_rejected": 0, "body_and_pins_supported": 3}
        r = population_review(p, {"diagnostics": d})
        self.assertEqual(r["estimated_board_relative_box_coverage"], .0083)
        self.assertEqual(r["supported_package_candidates"], 3)
        self.assertFalse(r["human_grade_verified"])
        self.assertEqual(r["decision_effect"], "none")
        self.assertFalse(p["dense"])

    def test_missing_or_invalid_mask_withholds_estimate(self):
        for coverage in (None, 0, -1, 101, float("nan"), True):
            with self.subTest(coverage=coverage):
                r = population_review({"count": 1, "density": .01},
                                      {"diagnostics": {"mask_coverage_pct": coverage}})
                self.assertIsNone(r["estimated_board_relative_box_coverage"])

    def test_inconsistent_coverage_withheld(self):
        r = population_review({"count": 2, "density": .9},
                              {"diagnostics": {"mask_coverage_pct": 10}})
        self.assertIsNone(r["estimated_board_relative_box_coverage"])
