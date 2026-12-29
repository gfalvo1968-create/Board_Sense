import unittest
import numpy as np
from routes.physical_layout_registration import compare_layouts, compare_reviewed_perspective

class PhysicalLayoutTests(unittest.TestCase):
    def setUp(self):
        self.a=np.array([[.08,.12],[.89,.10],[.13,.82],[.76,.91]])
    def test_reflected_opposite_face(self):
        b=self.a.copy()
        b[:,0]=1-b[:,0]
        result=compare_layouts(self.a,b[::-1])
        self.assertTrue(result["compatible"])
        self.assertEqual(result["matched_holes"],4)
        self.assertTrue(result["inspection_only"])
    def test_rotated_layout(self):
        b=self.a[:,::-1].copy()
        b[:,0]=1-b[:,0]
        self.assertTrue(compare_layouts(self.a,b)["compatible"])
    def test_small_measurement_error(self):
        self.assertTrue(compare_layouts(self.a,self.a+.008)["compatible"])
    def test_different_layout(self):
        b=self.a.copy()
        b[3]=[.52,.60]
        self.assertFalse(compare_layouts(self.a,b)["compatible"])
    def test_missing_hole(self):
        self.assertFalse(compare_layouts(self.a,self.a[:3])["compatible"])
    def test_duplicate_hole(self):
        b=self.a.copy()
        b[3]=b[0]
        self.assertFalse(compare_layouts(self.a,b)["compatible"])
    def test_collinear_holes(self):
        a=[[.1,.1],[.4,.1],[.8,.1]]
        self.assertFalse(compare_layouts(a,a)["compatible"])
    def test_nonfinite_or_invalid_coordinates(self):
        for val in (float("nan"),-1,2):
            b=self.a.copy()
            b[0,0]=val
            self.assertFalse(compare_layouts(self.a,b)["compatible"])

class ReviewedPerspectiveTests(unittest.TestCase):
    def setUp(self):
        self.a=np.array([[.15,.12],[.83,.15],[.84,.85],[.13,.82]])
        self.c=np.array([[.35,.31],[.65,.35],[.37,.67],[.66,.72]])
        self.b=self.a.copy()
        self.b[:,0]=1-self.b[:,0]
        self.d=self.c.copy()
        self.d[:,0]=1-self.d[:,0]
    def test_reflection_with_held_out_points(self):
        result=compare_reviewed_perspective(self.a,self.b,self.c,self.d)
        self.assertTrue(result["compatible"],result)
        self.assertEqual(result["held_out_count"],4)
        self.assertTrue(result["inspection_only"])
        self.assertFalse(result["independent_physical_identity_verified"])
    def test_wrong_held_out_point_rejects_alignment(self):
        self.d[0]+=[.08,0]
        self.assertFalse(compare_reviewed_perspective(self.a,self.b,self.c,self.d)["compatible"])
    def test_reused_anchor_is_not_independent(self):
        self.c[0]=self.a[0]
        self.d[0]=self.b[0]
        self.assertFalse(compare_reviewed_perspective(self.a,self.b,self.c,self.d)["compatible"])
    def test_missing_checks(self):
        self.assertFalse(compare_reviewed_perspective(self.a,self.b,self.c[:2],self.d[:2])["compatible"])

if __name__=="__main__":
    unittest.main()
