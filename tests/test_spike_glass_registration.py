import unittest
import numpy as np
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from routes.spike_glass_registration import compare, select_inspection_targets
from routes.photo_overlap_diagnostics import examine_photo_overlap

class GlassTests(unittest.TestCase):
    def test_missing_features_never_verify(self):
        result=compare(None,None)
        self.assertTrue(result["inspection_only"])
        self.assertFalse(result["independent_physical_identity_verified"])
        self.assertEqual(result["status"],"inconclusive")

    def test_duplicates_skip_glass(self):
        with TemporaryDirectory() as tmp:
            a,b=Path(tmp)/"a.jpg",Path(tmp)/"b.jpg"
            a.write_bytes(b"identical")
            b.write_bytes(b"identical")
            with patch("routes.photo_overlap_diagnostics._features",return_value=None), patch("routes.spike_glass_registration.features") as glass:
                result=examine_photo_overlap([a,b])
            glass.assert_not_called()
            self.assertEqual(result["duplicate_photo_pairs"],[[1,2]])
            self.assertFalse(result["independent_physical_identity_verified"])

    def test_diagnostics_cannot_verify_identity(self):
        with TemporaryDirectory() as tmp:
            a,b=Path(tmp)/"a.jpg",Path(tmp)/"b.jpg"
            a.write_bytes(b"a")
            b.write_bytes(b"b")
            with patch("routes.photo_overlap_diagnostics._features",return_value=None), patch("routes.spike_glass_registration.features",return_value=None):
                result=examine_photo_overlap([a,b])
            self.assertFalse(result["independent_physical_identity_verified"])
            self.assertTrue(result["pairs"][0]["spike_glass_registration"]["inspection_only"])

class TargetSelectionTests(unittest.TestCase):
    def setUp(self):
        self.points=np.array([(x,y) for y in (80,160,240,320,400) for x in (80,160,240,320,400)],dtype=np.float32)
        self.mask=np.full((480,480),255,dtype=np.uint8)
    def test_distributed_paired_regions(self):
        targets=select_inspection_targets(self.points,self.points,self.mask,self.mask)
        self.assertEqual(len(targets),4)
        for t in targets:
            self.assertTrue(t["inspection_only"])
            self.assertEqual(t["view_a_box"],t["view_b_box"])
            self.assertTrue(all(0<=v<=1 for v in t["view_a_box"]))
    def test_insufficient_points(self):
        self.assertEqual(select_inspection_targets(self.points[:5],self.points[:5],self.mask,self.mask),[])
    def test_unsupported_board_region(self):
        self.assertEqual(select_inspection_targets(self.points,self.points,self.mask,np.zeros_like(self.mask)),[])
    def test_clustered_landmarks_do_not_multiply_targets(self):
        p=np.array([(200+i%5,200+i//5) for i in range(25)],dtype=np.float32)
        self.assertEqual(len(select_inspection_targets(p,p,self.mask,self.mask)),1)

if __name__=="__main__":
    unittest.main()
