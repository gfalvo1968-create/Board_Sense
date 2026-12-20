import unittest
from pathlib import Path

import cv2

from routes.analysis_image import board_analysis_image
from routes.board_blueprint import _inspection_contact_row, generate_blueprint
from routes.board_region import board_region_mask


class ContactInspectionMarker(unittest.TestCase):
    def test_front_row_is_inspection_only_and_reverse_is_unmarked(self):
        root = Path(__file__).resolve().parents[3] / '.srf-reference-review' / 'board-A'
        if not root.exists():
            self.skipTest('private reference photos unavailable')
        with board_analysis_image(str(root / 'IMG_7111.jpeg')) as working:
            blueprint = generate_blueprint(working, [], root, edge_row_review=True)
        markers = [item for item in blueprint['component_index'] if item['detector_label'] == 'Edge contact row candidate']
        self.assertEqual(len(markers), 1)
        self.assertTrue(markers[0]['inspection_only'])
        self.assertIsNone(markers[0]['confidence'])
        self.assertIn('unverified', markers[0]['context_guard'])
        with board_analysis_image(str(root / 'IMG_7113.jpeg')) as working:
            image = cv2.imread(str(working))
            self.assertIsNone(_inspection_contact_row(image, board_region_mask(image)))
