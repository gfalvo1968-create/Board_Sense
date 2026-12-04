import unittest
from unittest.mock import patch
import hashlib
import io
import json
import zipfile
import cv2
import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from routes.recovered_library_loader import read_library
from routes.recovered_reference_review import ReferenceReview
from routes.recovered_library_status import router
from routes import recovered_library_status as status

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.image = np.random.default_rng(165).integers(0,256,(256,256),dtype=np.uint8)
        self.raw = cv2.imencode(".png",self.image)[1].tobytes()
        self.digest = hashlib.sha256(self.raw).hexdigest()
        self.record = dict(id=self.digest,sha256=self.digest,bytes=self.raw,approved=True,authorized=True)
        status._last_attempt = None
        status._cached = None

    def test_unapproved(self):
        result=ReferenceReview([{**self.record,"approved":False}]).inspect(self.image)
        self.assertEqual(result["approved_reference_count"],0)
        self.assertEqual(result["status"],"PENDING_VERIFICATION")

    def test_bad_digest(self):
        with self.assertRaises(ValueError):
            ReferenceReview([{**self.record,"sha256":"0"*64}])

    def test_self_match_excluded(self):
        result=ReferenceReview([self.record]).inspect(self.image,self.digest)
        self.assertEqual(result["candidates"],[])
        self.assertFalse(result["grade_authority"])

    def test_rotated_reference(self):
        review=ReferenceReview([self.record])
        result=review.inspect(np.rot90(self.image).copy())
        self.assertTrue(result["inspection_only"])
        self.assertFalse(result["identity_authority"])
        self.assertFalse(result["search_complete"])

    def test_invalid_archive(self):
        with self.assertRaises(ValueError):
            read_library(io.BytesIO(b"bad archive"))

    def test_endpoint_protection_and_cache(self):
        app=FastAPI()
        app.include_router(router)
        client=TestClient(app)
        path="/internal/reference-library/verify"
        with patch.dict("os.environ",{"RAILWAY_ENVIRONMENT_NAME":"production"}):
            self.assertEqual(client.post(path).status_code,404)
        with patch.dict("os.environ",{"RAILWAY_ENVIRONMENT_NAME":"staging","BOARD_SENSE_ENV":"staging"}):
            with patch.object(status,"_is_authorized_tester",return_value=False):
                self.assertEqual(client.post(path).status_code,403)
            with patch.object(status,"_is_authorized_tester",return_value=True), patch.object(status,"read_staging_bucket",return_value={"verified_count":325,"approved_count":0,"records":[]}) as reader:
                r=client.post(path)
                self.assertEqual(r.status_code,200)
                self.assertEqual(r.json()["verified_count"],325)
                self.assertFalse(r.json()["recognition_enabled"])
                self.assertIn("no-store",r.headers["cache-control"])
                self.assertTrue(client.post(path).json()["cached"])
                reader.assert_called_once_with(approved_ids=())

if __name__=="__main__":
    unittest.main()
