"""Focused regression tests for the new staging reference inspection."""
import unittest
from unittest.mock import patch, MagicMock
import tempfile
from pathlib import Path
import numpy as np
import cv2
from routes.recovered_perspective_review import PerspectiveReview, qualifies, transforms
from routes.recovered_dual_review import DualReferenceReview
from routes import recovered_live_inspection as live

class PerspectiveIntegrationTests(unittest.TestCase):
    def test_threshold_boundaries(self):
        self.assertTrue(qualifies(30,.60,.05))
        for args in [(29,.60,.05),(30,.59,.05),(30,.60,.049)]:
            self.assertFalse(qualifies(*args))

    def test_transform_count_and_self_exclusion(self):
        image=np.random.default_rng(42).integers(0,256,(160,200),dtype=np.uint8)
        self.assertEqual(len(list(transforms(image))),9)
        review=PerspectiveReview({"ref":image},{"ref":"digest"})
        result=review.inspect(image,"digest")
        self.assertEqual(result["candidates"],[])
        self.assertFalse(result["identity_authority"])
        self.assertFalse(result["grade_authority"])

    def test_dual_evidence_never_grants_authority(self):
        original=MagicMock()
        original.images={}
        original.hashes={}
        original.inspect.return_value={"status":"PENDING_VERIFICATION"}
        dual=DualReferenceReview(original)
        dual.perspective=MagicMock()
        dual.perspective.inspect.return_value={"status":"PERSPECTIVE_EVIDENCE"}
        result=dual.inspect(np.zeros((32,32),np.uint8),"digest")
        self.assertTrue(result["reference_evidence_present"])
        self.assertFalse(result["identity_authority"])
        self.assertFalse(result["grade_authority"])
        self.assertFalse(result["search_complete"])

    def test_production_disabled(self):
        with patch.dict("os.environ",{"RAILWAY_ENVIRONMENT_NAME":"staging","BOARD_SENSE_ENV":"production"}):
            self.assertEqual(live.inspect_case([])["status"],"unavailable")

    def test_incomplete_reference_load_fails_closed(self):
        with patch.dict("os.environ",{"RAILWAY_ENVIRONMENT_NAME":"staging","BOARD_SENSE_ENV":"staging"}), patch.object(live,"_review",None), patch.object(live,"_last_load",None), patch.object(live,"prepare_dual_review",return_value=({},324,MagicMock())):
            result=live.inspect_case([Path("a"),Path("b")])
            self.assertEqual(result["status"],"reference_load_failed")
            self.assertFalse(result["identity_authority"])

    def test_per_view_results_and_cache(self):
        review=MagicMock()
        review.inspect.return_value={"reference_evidence_present":True,"identity_authority":False,"grade_authority":False}
        with tempfile.TemporaryDirectory() as tmp:
            paths=[Path(tmp)/f"{i}.png" for i in range(2)]
            for p in paths: cv2.imwrite(str(p),np.zeros((32,32),np.uint8))
            with patch.dict("os.environ",{"RAILWAY_ENVIRONMENT_NAME":"staging","BOARD_SENSE_ENV":"staging"}), patch.object(live,"_review",None), patch.object(live,"_case",None), patch.object(live,"_last_load",None), patch.object(live,"prepare_dual_review",return_value=({"case_id":"test"},325,review)) as loader:
                for _ in range(2):
                    result=live.inspect_case(paths)
                    self.assertEqual(result["status"],"inspection_complete")
                    self.assertEqual([v["view_number"] for v in result["views"]],[1,2])
                loader.assert_called_once()
                self.assertEqual(review.inspect.call_count,4)

if __name__=="__main__":
    unittest.main()
