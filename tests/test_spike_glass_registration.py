import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from routes.spike_glass_registration import compare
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

if __name__=="__main__":
    unittest.main()
