import unittest
import numpy as np
from routes.board_visual import _edge_row_review
from routes.reference_reasoner import build_reference_matches


class EdgeRowReview(unittest.TestCase):
    def scene(self):
        image = np.zeros((300, 500, 3), np.uint8)
        image[40:190, 50:450] = (35, 85, 25)
        for x in range(60, 440, 6):
            image[190:220, x:x+4] = (45, 140, 185)
        image[190:220, 225:250] = 0
        return image

    def test_rotated_row(self):
        for turn in range(4):
            self.assertTrue(_edge_row_review(np.rot90(self.scene(), turn)))

    def test_internal_row(self):
        image = self.scene()
        image[220:, 50:450] = (35, 85, 25)
        self.assertFalse(_edge_row_review(image))

    def test_solid_strip(self):
        image = self.scene()
        image[190:220, 60:440] = (45, 140, 185)
        self.assertFalse(_edge_row_review(image))

    def test_review_cannot_confirm_plating(self):
        result = build_reference_matches({}, {"edge_row_review": True}, {}, {}, {})
        self.assertEqual(result["top_hypothesis"]["type"], "Possible expansion card")
        self.assertFalse(result["gold_finger_geometry_confirmed"])
        self.assertEqual(result["gold_finger_proof"]["contact_count"], 0)
        self.assertFalse(result["matches"])
