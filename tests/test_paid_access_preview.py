import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError, URLError
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient
from routes import paid_access_preview as p

ID = "11111111-1111-4111-8111-111111111111"
HEADERS = {"Authorization": "Bearer " + "a"*30}
ENV = {"BOARD_SENSE_PAID_REVIEW": "1", "BOARD_SENSE_ENV": "staging",
       "RAILWAY_ENVIRONMENT_NAME": "staging", "SCRAPRADAR_PILOT_ORIGIN": "https://market.example.org"}


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, ENV)
        self.env.start()
        self.addCleanup(self.env.stop)
        app = FastAPI()
        app.include_router(p.router)
        self.client = TestClient(app)
        self.url = "/paid-access-preview/" + ID
        self.good = {"environment": "sandbox", "live_access_enabled": False,
            "board_access": True, "period_end": (datetime.now(timezone.utc)+timedelta(days=1)).isoformat()}

    def test_disabled_by_default_and_in_production(self):
        for env in [{"BOARD_SENSE_PAID_REVIEW": "0"}, {"BOARD_SENSE_ENV": "production"},
                    {"RAILWAY_ENVIRONMENT_NAME": "production"}]:
            with patch.dict(os.environ, env), patch.object(p, "fetch_access") as fetch:
                self.assertEqual(self.client.get(self.url, headers=HEADERS).status_code, 404)
                fetch.assert_not_called()

    def test_missing_or_bad_identity(self):
        with patch.object(p, "fetch_access") as fetch:
            self.assertEqual(self.client.get(self.url).status_code, 401)
            self.assertEqual(self.client.get(self.url, headers={"Authorization":"Bearer x"}).status_code, 401)
            self.assertEqual(self.client.get("/paid-access-preview/not-a-uuid", headers=HEADERS).status_code, 422)
            fetch.assert_not_called()

    def test_verified_preview_never_enables_analysis(self):
        with patch.object(p, "fetch_access", return_value=self.good) as fetch:
            result = self.client.get(self.url, headers=HEADERS)
            self.assertEqual(result.status_code, 200)
            self.assertFalse(result.json()["analysis_enabled"])
            self.assertEqual(result.headers["cache-control"], "no-store")
            fetch.assert_called_once_with(UUID(ID), "a"*30)

    def test_invalid_and_expired_responses_denied(self):
        for data, status in [(dict(self.good, environment="live"), 503),
            (dict(self.good, live_access_enabled=True), 503), (dict(self.good, board_access="true"), 503),
            (dict(self.good, board_access=False), 403), (dict(self.good, period_end="2000-01-01T00:00:00Z"), 403),
            (dict(self.good, period_end=None), 403), ([], 503)]:
            with self.subTest(data=data), patch.object(p, "fetch_access", return_value=data):
                self.assertEqual(self.client.get(self.url, headers=HEADERS).status_code, status)

    def test_transport_uses_configured_origin_and_bearer(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(self.good).encode()
        with patch.object(p, "build_opener") as opener:
            opener.return_value.open.return_value = response
            self.assertEqual(p.fetch_access(UUID(ID), "secret"), self.good)
            req = opener.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url, ENV["SCRAPRADAR_PILOT_ORIGIN"] + "/api/paypal/pilot/access/" + ID)
            self.assertEqual(req.get_header("Authorization"), "Bearer secret")
            self.assertIsInstance(opener.call_args.args[0], p.NoRedirect)

    def test_unavailable_and_redirect_fail_closed(self):
        for error, status in [(URLError("offline"), 503),
                (HTTPError("https://example.org", 302, "redirect", {}, None), 503),
                (HTTPError("https://example.org", 403, "denied", {}, None), 403)]:
            with patch.object(p, "build_opener") as opener:
                opener.return_value.open.side_effect = error
                self.assertEqual(self.client.get(self.url, headers=HEADERS).status_code, status)

    def test_invalid_origins_rejected(self):
        for value in ["http://example.org", "https://user@example.org", "https://127.0.0.1",
                      "https://example.org/path", "https://example.org?x=1", ""]:
            with self.subTest(value=value), patch.dict(os.environ, {"SCRAPRADAR_PILOT_ORIGIN": value}):
                self.assertEqual(self.client.get(self.url, headers=HEADERS).status_code, 503)
