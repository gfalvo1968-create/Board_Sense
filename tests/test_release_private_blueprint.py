import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import cv2
import numpy as np
from routes import board_blueprint as bp

class PrivateBlueprintTest(unittest.TestCase):
    def test_inline_preview_no_artifact(self):
        image = np.full((800, 1600, 3), 100, dtype=np.uint8)
        mask = np.full(image.shape[:2], 255, dtype=np.uint8)
        region = {"x": 200, "y": 200, "w": 100, "h": 80, "type": "IC-like package", "confidence": 90}
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.png"
            output = Path(directory) / "public"
            self.assertTrue(cv2.imwrite(str(source), image))
            with patch.object(bp, "inspect_frame", return_value={}), patch.object(bp, "board_region_mask", return_value=mask), patch.object(bp, "detect_motherboard", return_value={}), patch.object(bp, "region_on_board", return_value=True), patch.object(bp, "_rank_regions", return_value=[region]):
                result = bp.generate_blueprint(source, [region], output)
            self.assertTrue(result["available"])
            self.assertEqual(result["delivery_mode"], "inline_no_store")
            self.assertFalse(output.exists())
            self.assertNotIn("image_filename", result)
            prefix, encoded = result["image_url"].split(",", 1)
            self.assertEqual(prefix, "data:image/jpeg;base64")
            decoded = cv2.imdecode(np.frombuffer(base64.b64decode(encoded, validate=True), dtype=np.uint8), cv2.IMREAD_COLOR)
            self.assertEqual(decoded.shape[:2], (600, 1200))
            self.assertEqual(result["coordinate_space"]["width"], 1600)
            self.assertEqual(result["coordinate_space"]["height"], 800)
            self.assertEqual(result["component_index"][0]["box"], {"x":200,"y":200,"w":100,"h":80})

if __name__ == "__main__":
    unittest.main()
