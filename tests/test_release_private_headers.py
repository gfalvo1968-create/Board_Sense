import unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from routes.upload_security import PrivateResponseNoStoreMiddleware, UploadBodyLimitMiddleware

class PrivateHeadersTests(unittest.TestCase):
    def test_private_success_error_and_public_health(self):
        app = FastAPI()
        app.add_middleware(UploadBodyLimitMiddleware)
        app.add_middleware(PrivateResponseNoStoreMiddleware)
        @app.get("/free-usage")
        def usage():
            return {"remaining": 1}
        @app.get("/health")
        def health():
            return {"ok": True}
        with TestClient(app) as client:
            for response in (client.get("/free-usage"), client.post("/analyze"), client.post("/analyze", headers={"content-length": "999999999"})):
                self.assertEqual(response.headers["cache-control"], "private, no-store, max-age=0")
                self.assertEqual(response.headers["x-content-type-options"], "nosniff")
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertNotIn("cache-control", client.get("/health").headers)

if __name__ == "__main__":
    unittest.main()
