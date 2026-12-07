import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
import base64
import cv2
import numpy as np
from routes import board_blueprint as bp

class BlueprintCoordinateSpaceTests(unittest.TestCase):
 def test_blueprint_coordinate_space(self):
  with TemporaryDirectory() as directory:
   self.check_coordinates(Path(directory))
 def check_coordinates(self, tmp_path):
    source = np.full((900, 1800, 3), 80, dtype=np.uint8)
    photo = tmp_path / "board.jpg"
    assert cv2.imwrite(str(photo), source)
    region = {"x": 300, "y": 200, "w": 100, "h": 80, "type": "Gold finger / edge contact", "confidence": 0.9, "_blueprint_score": 9}
    with patch.object(bp, "inspect_frame", return_value={"block_analysis": False}), patch.object(bp, "board_region_mask", return_value=np.ones(source.shape[:2], dtype=np.uint8)), patch.object(bp, "detect_motherboard", return_value={}), patch.object(bp, "region_on_board", return_value=True), patch.object(bp, "_rank_regions", return_value=[region]):
        result = bp.generate_blueprint(photo, [region], tmp_path)
    assert result["available"] is True
    assert result["coordinate_space"] == {"kind": "source_image_pixels", "width": 1800, "height": 900, "preview_width": 1200, "preview_height": 600}
    assert result["component_index"][0]["box"] == {"x": 300, "y": 200, "w": 100, "h": 80}
    decoded = cv2.imdecode(np.frombuffer(base64.b64decode(result["image_url"].split(",", 1)[1]), dtype=np.uint8), cv2.IMREAD_COLOR)
    assert decoded.shape[:2] == (600, 1200)
