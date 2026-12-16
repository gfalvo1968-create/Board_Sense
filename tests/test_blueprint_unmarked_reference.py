"""Blueprint preview fallbacks must never invent a marker or bypass frame identity."""
import base64
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import cv2
import numpy as np
from PIL import Image
from routes import board_blueprint as blueprint
from routes.analysis_image import board_analysis_image

class ReferencePreviewTests(unittest.TestCase):
    def test_outline_failure_returns_oriented_unmarked_derivative(self):
        with TemporaryDirectory() as d:
            path = Path(d)/"rotated.jpg"
            source = Image.new("RGB", (1600,800), "red")
            source.paste("blue",(800,0,1600,800))
            exif=Image.Exif();exif[274]=6
            source.save(path,exif=exif)
            with board_analysis_image(str(path)) as oriented:
                with patch.object(blueprint,"inspect_frame",return_value={"block_analysis":False}), \
                     patch.object(blueprint,"board_region_mask",return_value=np.zeros((1600,800),np.uint8)), \
                     patch.object(blueprint,"detect_motherboard") as detector:
                    result=blueprint.generate_blueprint(oriented,[{"type":"Gold finger / edge contact"}],d)
                detector.assert_not_called()
            self.assertFalse(result["available"])
            self.assertEqual(result["delivery_mode"],"inline_reference_no_store")
            self.assertEqual(result["component_index"],[])
            self.assertEqual(result["marker_count"],0)
            with Image.open(BytesIO(base64.b64decode(result["image_url"].split(",",1)[1]))) as image:
                self.assertEqual(image.size,(600,1200))
                self.assertFalse(image.getexif())
                r,g,b=image.getpixel((300,100));self.assertGreater(r,b)
                r,g,b=image.getpixel((300,1100));self.assertGreater(b,r)
            self.assertEqual(list(Path(d).iterdir()),[path])

    def test_multi_board_gate_remains_withheld(self):
        with TemporaryDirectory() as d:
            path=Path(d)/"photo.png"
            cv2.imwrite(str(path),np.zeros((30,50,3),np.uint8))
            with patch.object(blueprint,"inspect_frame",return_value={"block_analysis":True}), \
                 patch.object(blueprint,"board_region_mask") as region:
                result=blueprint.generate_blueprint(str(path),[],d)
            region.assert_not_called()
            self.assertFalse(result["available"])
            self.assertNotIn("image_url",result)

if __name__=="__main__":
    unittest.main()
