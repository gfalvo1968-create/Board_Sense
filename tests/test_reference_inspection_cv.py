"""Synthetic-only CV and library regression. No staging access or private images."""
import hashlib
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import zipfile

import cv2
import numpy as np
from routes import spike_glass_registration as glass
from routes import recovered_live_inspection as live
from routes.recovered_library_loader import read_library

class ReferenceComputerVisionTests(unittest.TestCase):
    def test_registered_landmarks_are_bounded_and_advisory(self):
        points = [(float(x),float(y)) for x in range(100,501,80)
                  for y in range(100,501,80)]
        key_a = [cv2.KeyPoint(x,y,10) for x,y in points]
        key_b = [cv2.KeyPoint(x+8,y+4,10) for x,y in points]
        desc = np.random.default_rng(98).random((len(points),128),dtype=np.float32)
        mask = np.full((600,600),255,np.uint8)
        evidence=glass.compare((key_a,desc,mask),(key_b,desc.copy(),mask))
        self.assertEqual(evidence["status"],"same_face_overlap_candidate")
        self.assertTrue(evidence["inspection_only"])
        self.assertFalse(evidence["independent_physical_identity_verified"])
        self.assertGreaterEqual(evidence["inliers"],24)
        self.assertGreaterEqual(min(evidence["coverage"]),.25)
        targets=evidence["inspection_targets"]
        self.assertGreaterEqual(len(targets),1)
        self.assertLessEqual(len(targets),4)
        for target in targets:
            self.assertTrue(target["inspection_only"])
            for key in ("view_a_box","view_b_box"):
                x0,y0,x1,y1=target[key]
                self.assertTrue(0<=x0<x1<=1 and 0<=y0<y1<=1)

    def test_missing_cv_evidence_is_inconclusive(self):
        self.assertEqual(glass.compare(None,None)["status"],"inconclusive")

    def test_reference_reply_strips_private_identifiers(self):
        evidence={"perspective":{"status":"PERSPECTIVE_EVIDENCE","candidates":[
            {"reference_id":"private-id","inliers":40,"ratio":.8,"coverage":.3}]},
            "original":{"status":"REVIEW_RELATED","candidates":[{"reference_id":"private-id"}]}}
        review=Mock();review.inspect.return_value=evidence
        env={"BOARD_SENSE_REFERENCE_INSPECTION":"1","BOARD_SENSE_ENV":"staging",
             "RAILWAY_ENVIRONMENT_NAME":"staging"}
        with TemporaryDirectory() as folder, patch.dict(os.environ,env,clear=True), patch.object(live,"_review",review):
            paths=[Path(folder)/"a.png",Path(folder)/"b.png"]
            for p in paths:
                self.assertTrue(cv2.imwrite(str(p),np.full((80,80),128,np.uint8)))
            result=live.inspect_case(paths)
        self.assertEqual(result["status"],"inspection_complete")
        self.assertFalse(result["grade_authority"])
        self.assertFalse(result["identity_authority"])
        self.assertNotIn("private-id",json.dumps(result))
        self.assertEqual([v["view_number"] for v in result["views"]],[1,2])

    def test_synthetic_archive_checks_integrity_without_network(self):
        b=io.BytesIO(); rows=[]
        with zipfile.ZipFile(b,"w") as z:
            for i in range(325):
                raw=("synthetic-%d"%i).encode();digest=hashlib.sha256(raw).hexdigest()
                path="images/"+digest+".png"
                z.writestr(path,raw);rows.append({"sha256":digest,"path":path})
            z.writestr("library_index.json",json.dumps(rows))
        expected=hashlib.sha256(b.getvalue()).hexdigest()
        result=read_library(b,approved_ids=[rows[0]["sha256"]],expected_sha256=expected)
        self.assertEqual((result["verified_count"],result["approved_count"]),(325,1))
        with self.assertRaises(ValueError):
            read_library(b,expected_sha256="0"*64)

if __name__=="__main__":
    unittest.main()
