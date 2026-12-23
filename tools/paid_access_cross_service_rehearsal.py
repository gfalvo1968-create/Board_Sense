"""Offline integration rehearsal using the two pinned review worktrees.

From the Board Sense checkout, run
PYTHONPATH=.:/path/to/scrapradar-review python tools/paid_access_cross_service_rehearsal.py
The other checkout must contain the matching Scrap Radar review code and a
synthetic customer_auth_config.json for this offline test.
"""
import io
import json
import os
import socket
import tempfile
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
import customer_accounts
import paypal_checkout
import paid_access_pilot
import paid_case_lifecycle as market_lifecycle
from routes import paid_access_preview, paid_case_lifecycle as board_lifecycle
from types import SimpleNamespace

OWNER = {"id": "11111111-1111-4111-8111-111111111111",
         "email": "support@scrapradarfamily.com"}
plans, subscriptions = {}, {}


def provider(path, body=None, request_id=None):
    if path == "/v1/catalogs/products":
        return {"id": "PROD-TEST123"}
    if path == "/v1/billing/plans":
        key = "P-TEST" + str(len(plans)+1)
        plans[key] = dict(body, id=key)
        return plans[key]
    if path.startswith("/v1/billing/plans/"):
        return plans[path.split("/")[-1]]
    if path == "/v1/billing/subscriptions":
        key = "I-TEST" + str(len(subscriptions)+1)
        now = datetime.now(timezone.utc)
        subscriptions[key] = dict(body, id=key, status="ACTIVE", billing_info={
            "last_payment": {"time": (now-timedelta(minutes=1)).isoformat(),
                "amount": {"currency_code": "USD", "value": "29.95"}},
            "next_billing_time": (now+timedelta(days=29)).isoformat(),
            "failed_payments_count": 0})
        return dict(subscriptions[key], links=[{"rel": "approve", "href":
            "https://www.sandbox.paypal.com/webapps/billing/subscriptions?ba_token=TEST"}])
    if "/transactions?" in path:
        sub = subscriptions[path.split("/")[4]]
        last = sub["billing_info"]["last_payment"]
        return {"transactions": [{"id": "SALE-TEST", "status": "COMPLETED",
            "time": last["time"], "amount_with_breakdown": {"gross_amount": last["amount"]}}]}
    return subscriptions[path.split("/")[-1]]


def main():
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        env = {"SCRAPRADAR_DB_PATH": tmp+"/sandbox.db", "PAYPAL_ENVIRONMENT": "sandbox",
            "PAYPAL_PILOT_PUBLIC_ORIGIN": "", "BOARD_SENSE_PAID_REVIEW": "1",
            "BOARD_SENSE_ENV": "staging", "RAILWAY_ENVIRONMENT_NAME": "staging",
            "SCRAPRADAR_PILOT_ORIGIN": "https://market.example.org",
            "BOARD_SENSE_PAID_LIFECYCLE_PILOT": "1",
            "BOARD_SENSE_PAID_BRIDGE_SECRET": "offline-test-secret-" + "x"*40}
        stack.enter_context(patch.dict(os.environ, env))
        def deny(*args, **kwargs):
            raise RuntimeError("External network disabled")
        stack.enter_context(patch.object(socket.socket, "connect", deny))
        stack.enter_context(patch.object(socket, "create_connection", deny))
        stack.enter_context(patch.object(paypal_checkout, "api", side_effect=provider))

        def identity(request: Request):
            if request.headers.get("authorization") != "Bearer " + "a"*30:
                raise HTTPException(401, "Invalid test identity")
            return OWNER
        market = FastAPI()
        market.include_router(paypal_checkout.router)
        market.include_router(paid_access_pilot.router)
        market.include_router(market_lifecycle.router)
        market.dependency_overrides[customer_accounts.verified_customer] = identity
        market_client = TestClient(market)
        headers = {"Authorization": "Bearer " + "a"*30}
        purchase = market_client.post("/api/paypal/pilot/checkout", json={"plan":"board_sense"}, headers=headers)
        assert purchase.status_code == 200, purchase.text
        intent = purchase.json()["intent"]

        class LocalTransport:
            def open(self, req, timeout):
                headers = dict(req.header_items())
                if req.get_method() == "POST":
                    result = market_client.post(urlsplit(req.full_url).path, content=req.data, headers=headers)
                else:
                    result = market_client.get(urlsplit(req.full_url).path, headers=headers)
                if result.status_code != 200:
                    raise HTTPError(req.full_url, result.status_code, "denied", {}, None)
                return io.BytesIO(result.content)
        stack.enter_context(patch.object(paid_access_preview, "build_opener", return_value=LocalTransport()))
        stack.enter_context(patch.object(board_lifecycle, "build_opener", return_value=LocalTransport()))
        board = FastAPI()
        board.include_router(paid_access_preview.router)
        client = TestClient(board)
        url = "/paid-access-preview/" + intent
        result = client.get(url, headers=headers)
        assert result.status_code == 200, result.text
        assert result.json()["analysis_enabled"] is False
        assert client.get(url, headers={"Authorization":"Bearer "+"b"*30}).status_code == 403
        request = SimpleNamespace(headers={"authorization": headers["Authorization"]})
        with board_lifecycle.PaidCaseReview(request, intent, "a"*64) as case:
            case_id = case.pause()
        with board_lifecycle.PaidCaseReview(request, intent, "a"*64, case_id=case_id, confirmed=True) as case:
            case.complete()
        try:
            with board_lifecycle.PaidCaseReview(request, intent, "a"*64, case_id=case_id, confirmed=True):
                raise AssertionError("Completed case must not run again")
        except board_lifecycle.PaidCaseDenied:
            pass
        try:
            with board_lifecycle.PaidCaseReview(request, intent, "b"*64):
                raise RuntimeError("Simulated analysis failure")
        except RuntimeError:
            pass
        sub = next(iter(subscriptions.values()))
        sub["status"] = "CANCELLED"
        assert client.get(url, headers=headers).status_code == 403
        with patch.dict(os.environ, {"RAILWAY_ENVIRONMENT_NAME":"production"}):
            assert client.get(url, headers=headers).status_code == 404
        print("PASS: simulated checkout, preview, reserve/pause/confirm/complete, duplicate denial and failure cleanup; zero external sockets")


if __name__ == "__main__":
    main()
