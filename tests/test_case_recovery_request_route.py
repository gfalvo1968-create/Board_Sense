import os
import unittest
from unittest.mock import patch, Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from routes import case_recovery_route as route
from routes import case_report_recovery_client as recovery
from routes.case_reservation_client import ReservationUnavailable
from routes.upload_security import UploadBodyLimitMiddleware, PrivateResponseNoStoreMiddleware
from routes.origin_security import OriginProtectionMiddleware


class RecoveryRouteTests(unittest.TestCase):
    def setUp(self):
        app=FastAPI()
        app.add_middleware(UploadBodyLimitMiddleware)
        app.add_middleware(OriginProtectionMiddleware)
        app.add_middleware(PrivateResponseNoStoreMiddleware)
        app.include_router(route.router)
        self.client=TestClient(app)
        self.env=patch.dict(os.environ,{"BOARD_SENSE_REPORT_RECOVERY":"1","BOARD_SENSE_ORIGIN_KEY":""})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.receipt="a"*64

    def post(self, **kwargs):
        return self.client.post("/recover-case",**kwargs)

    def assert_private(self,response):
        self.assertIn("no-store",response.headers["cache-control"])
        self.assertEqual(response.headers["referrer-policy"],"no-referrer")
        self.assertNotIn(self.receipt,response.text)

    def test_flag_default_off(self):
        with patch.dict(os.environ,{"BOARD_SENSE_REPORT_RECOVERY":"0"}), patch.object(recovery,"RecoverySession") as session:
            response=self.post(json={"receipt":self.receipt})
            self.assertEqual(response.status_code,404)
            session.assert_not_called()
            self.assert_private(response)

    def test_post_only(self):
        response=self.client.get("/recover-case")
        self.assertEqual(response.status_code,405)
        self.assert_private(response)

    def test_valid_report(self):
        report={"status":"success","allowance_consumed":True,"views":[{"view_number":1}]}
        with patch.object(recovery,"RecoverySession") as session:
            session.return_value.read_internal.return_value=report
            response=self.post(json={"receipt":self.receipt})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json(),report)
            self.assertEqual(session.call_args.args[1],self.receipt)
            session.return_value.read_internal.assert_called_once_with()
            session.return_value.complete.assert_not_called()
            session.return_value.require_ready.assert_not_called()
            self.assert_private(response)

    def test_unavailable_and_denied(self):
        with patch.object(recovery,"RecoverySession") as session:
            session.return_value.read_internal.return_value=None
            response=self.post(json={"receipt":self.receipt})
            self.assertEqual(response.status_code,404)
            self.assert_private(response)
            session.return_value.read_internal.side_effect=recovery.RecoveryRateLimited("test")
            response=self.post(json={"receipt":self.receipt})
            self.assertEqual(response.status_code,429)
            self.assertEqual(response.headers["retry-after"],"60")
            self.assert_private(response)
            session.return_value.read_internal.side_effect=ReservationUnavailable("test secret")
            response=self.post(json={"receipt":self.receipt})
            self.assertEqual(response.status_code,503)
            self.assertNotIn("test secret",response.text)
            self.assert_private(response)

    def test_malformed_body_never_reaches_database(self):
        with patch.object(recovery,"RecoverySession") as session:
            for body in ("not-json",'{"receipt":"bad"}','{"receipt":"'+self.receipt+'","visitor":"override"}',
                         '{"receipt":"'+self.receipt+'","receipt":"'+self.receipt+'"}',
                         '["'+self.receipt+'"]'):
                with self.subTest(body=body):
                    response=self.post(content=body,headers={"content-type":"application/json"})
                    self.assertEqual(response.status_code,400)
                    self.assert_private(response)
            session.assert_not_called()

    def test_query_and_content_type_rejected(self):
        with patch.object(recovery,"RecoverySession") as session:
            response=self.client.post("/recover-case?other=value",json={"receipt":self.receipt})
            self.assertEqual(response.status_code,400)
            self.assert_private(response)
            response=self.post(data={"receipt":self.receipt})
            self.assertEqual(response.status_code,400)
            self.assert_private(response)
            session.assert_not_called()

    def test_body_limit_declared_and_streamed(self):
        with patch.object(recovery,"RecoverySession") as session:
            response=self.post(content="x"*257,headers={"content-type":"application/json"})
            self.assertEqual(response.status_code,413)
            self.assert_private(response)
            response=self.post(content=iter([b"x"*150,b"x"*150]),headers={"content-type":"application/json"})
            self.assertEqual(response.status_code,413)
            self.assert_private(response)
            session.assert_not_called()

    def test_configured_origin_protection(self):
        with patch.dict(os.environ,{"BOARD_SENSE_ORIGIN_KEY":"z"*32}), patch.object(recovery,"RecoverySession") as session:
            response=self.post(json={"receipt":self.receipt})
            self.assertEqual(response.status_code,403)
            self.assert_private(response)
            session.assert_not_called()
            session.return_value.read_internal.return_value=None
            response=self.post(json={"receipt":self.receipt},headers={"x-scrap-radar-origin-key":"z"*32})
            self.assertEqual(response.status_code,404)
            session.return_value.read_internal.assert_called_once_with()
            self.assert_private(response)


if __name__ == "__main__":
    unittest.main()
