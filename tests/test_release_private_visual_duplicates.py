import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image
from routes.photo_overlap_diagnostics import examine_photo_overlap, near_identical_jpeg_pairs

class VisualDuplicates(unittest.TestCase):
    def test_reencoded_duplicate_and_changed_region(self):
        with tempfile.TemporaryDirectory() as tmp:
            a,b,c = [Path(tmp)/name for name in ("a.jpg","b.jpg","c.jpg")]
            rng = np.random.default_rng(42)
            pixels = rng.integers(0,256,(512,512),dtype=np.uint8)
            # Smooth textured fixture, avoiding compression-sensitive pixel noise.
            from PIL import ImageFilter
            im = Image.fromarray(pixels).filter(ImageFilter.GaussianBlur(1))
            im.save(a,quality=98)
            im.save(b,quality=97)
            self.assertNotEqual(a.read_bytes(),b.read_bytes())
            changed = np.array(im).copy()
            changed[128:192,128:192] = 255
            Image.fromarray(changed).save(c,quality=98)
            self.assertEqual(near_identical_jpeg_pairs([a,b,c]), [[1,2]])
            with patch("routes.photo_overlap_diagnostics._features",return_value=None):
                result = examine_photo_overlap([a,b,c])
            self.assertEqual(result["duplicate_photo_pairs"],[[1,2]])
            pair = result["pairs"][0]
            self.assertEqual(pair["status"],"duplicate_upload")
            self.assertFalse(pair["exact_duplicate"])
            self.assertTrue(pair["visual_duplicate_candidate"])
            self.assertFalse(pair["independent_physical_identity_verified"])
            self.assertNotIn("geometric_inliers",pair)

if __name__ == "__main__":
    unittest.main()
