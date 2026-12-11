"""Synthetic registration tests; not validation of unique physical identity."""
import unittest
import cv2
import numpy as np
from routes.landmark_registration import compare_landmarks
from routes.physical_layout_registration import compare_layouts

def specimen(seed):
    rng = np.random.default_rng(seed)
    image = np.zeros((640, 640), np.uint8)
    mask = np.zeros_like(image)
    mask[40:600, 40:600] = 255
    image[40:600, 40:600] = 70
    for _ in range(300):
        x, y = map(int, rng.integers(65, 575, 2))
        cv2.circle(image, (x,y), int(rng.integers(3,12)),
                   int(rng.integers(100,255)), -1)
    return image, mask

class LandmarkRegression(unittest.TestCase):
    def test_same_face_rotation(self):
        a, mask = specimen(12)
        matrix = cv2.getRotationMatrix2D((320,320), 8, .95)
        b = cv2.warpAffine(a, matrix, (640,640))
        mb = cv2.warpAffine(mask, matrix, (640,640), flags=cv2.INTER_NEAREST)
        result = compare_landmarks(a,b,mask,mb)
        self.assertTrue(result["supported"], result)
        self.assertTrue(result["inspection_only"])

    def test_unrelated_texture(self):
        a, ma = specimen(12)
        b, mb = specimen(99)
        result = compare_landmarks(a,b,ma,mb)
        self.assertFalse(result["supported"], result)

    def test_missing_mask(self):
        a, ma = specimen(12)
        self.assertFalse(compare_landmarks(a,a,ma,None)["supported"])

    def test_identical_layout_is_not_identity(self):
        a, ma = specimen(12)
        result = compare_landmarks(a,a.copy(),ma,ma.copy())
        self.assertTrue(result["inspection_only"])
        # Identical manufactured layouts can match. Never infer unique identity.

    def test_reverse_face_geometry(self):
        a = [[.1,.1],[.8,.15],[.2,.85],[.75,.7]]
        b = [[1-x,y] for x,y in a]
        result = compare_layouts(a,b)
        self.assertTrue(result["compatible"], result)
        self.assertTrue(result["inspection_only"])

if __name__ == "__main__":
    unittest.main()
