import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from routes.component_discriminator import discriminate_components, _winding_has_board_support, _winding_stripe_support


class WindingSupportTests(unittest.TestCase):
    def test_copper_patch_and_irregular_contacts_do_not_prove_winding(self):
        mask = np.zeros((80, 100), np.uint8)
        cv2.rectangle(mask, (15, 15), (75, 65), 255, -1)
        self.assertFalse(_winding_stripe_support(mask, 15, 15, 61, 51))
        mask[:] = 0
        for x in (16, 24, 37, 55, 68):
            cv2.rectangle(mask, (x, 15), (x + 3, 65), 255, -1)
        self.assertFalse(_winding_stripe_support(mask, 15, 15, 61, 51))


    def test_rim_stripes_do_not_count_as_interior_winding(self):
        image = np.full((300, 400, 3), (40, 100, 35), np.uint8)
        for x in range(100, 160, 6):
            cv2.rectangle(image, (x, 100), (x + 3, 150), (15, 105, 220), -1)
        with tempfile.TemporaryDirectory() as directory:
            path = directory + '/sample.png'
            self.assertTrue(cv2.imwrite(path, image))
            for left, expected in ((0, 1), (101, 0)):
                mask = np.full(image.shape[:2], 255, np.uint8)
                mask[:, :left] = 0
                with patch('routes.component_discriminator._board_mask', return_value=mask):
                    self.assertEqual(discriminate_components(path)['magnetic_winding_like'], expected)

    def test_each_edge_and_small_void(self):
        mask = np.full((100, 100), 255, np.uint8)
        mask[39, 45] = 0
        self.assertTrue(_winding_has_board_support(mask, 40, 40, 20, 20))
        for x, y in ((0, 40), (40, 0), (80, 40), (40, 80)):
            self.assertFalse(_winding_has_board_support(mask, x, y, 20, 20))
