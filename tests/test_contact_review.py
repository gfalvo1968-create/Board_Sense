import unittest
import cv2
import numpy as np
from routes.object_gate import _possible_contact_row

class ContactReview(unittest.TestCase):
    def test_contact_pattern_requires_context_and_gap(self):
        image = np.zeros((300, 500, 3), np.uint8)
        def detect(a):
            return _possible_contact_row(cv2.cvtColor(a, cv2.COLOR_BGR2HSV),
                                         cv2.cvtColor(a, cv2.COLOR_BGR2GRAY))
        for x in range(60, 440, 6):
            image[190:220,x:x+4] = (45,140,185)
        self.assertFalse(detect(image))
        image[40:190,50:450] = (35,85,25)
        self.assertFalse(detect(image))
        image[190:220,225:250] = 0
        for i in range(4):
            self.assertTrue(detect(np.rot90(image,i)))
        image[190:] = 0
        self.assertFalse(detect(image))
