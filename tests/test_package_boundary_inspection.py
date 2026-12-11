import unittest
import cv2
import numpy as np
from routes.package_boundary_inspection import boundary_proposals

class BoundaryInspectionTests(unittest.TestCase):
    def test_package_with_mask_hole(self):
        image=np.full((600,800),100,np.uint8)
        mask=np.full_like(image,255)
        cv2.rectangle(image,(240,180),(430,370),30,-1)
        mask[180:371,240:431]=0
        before=mask.copy()
        boxes=boundary_proposals(image,mask)
        self.assertTrue(any(abs(x-240)<8 and abs(y-180)<8 and abs(w-191)<15 and abs(h-191)<15 for x,y,w,h in boxes),boxes)
        np.testing.assert_array_equal(mask,before)
    def test_no_board_support(self):
        image=np.full((600,800),100,np.uint8)
        mask=np.zeros_like(image)
        cv2.rectangle(image,(240,180),(430,370),30,-1)
        self.assertEqual(boundary_proposals(image,mask),[])
    def test_blank_or_round(self):
        image=np.full((600,800),100,np.uint8)
        mask=np.full_like(image,255)
        self.assertEqual(boundary_proposals(image,mask),[])
        cv2.circle(image,(400,300),100,30,-1)
        self.assertEqual(boundary_proposals(image,mask),[])
