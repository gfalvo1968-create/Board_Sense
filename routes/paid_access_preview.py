"""Staging-only, read-only bridge to the owner sandbox access pilot.

This endpoint never authorizes analysis or consumes an allowance.
"""
import json
import os
from datetime import datetime, timezone
from ipaddress import ip_address
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request as URLRequest, build_opener
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response

router = APIRouter()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def enabled():
    return (os.getenv("BOARD_SENSE_PAID_REVIEW") == "1" and
            os.getenv("BOARD_SENSE_ENV", "").lower() == "staging" and
            os.getenv("RAILWAY_ENVIRONMENT_NAME", "staging").lower() != "production")


def origin():
    raw = os.getenv("SCRAPRADAR_PILOT_ORIGIN", "").rstrip("/")
    try:
        u = urlsplit(raw)
        if (u.scheme != "https" or not u.hostname or u.username or u.password or
            u.path or u.query or u.fragment or u.port not in (None, 443)):
            raise ValueError()
        try:
            address = ip_address(u.hostname)
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            raise ValueError()
    except ValueError:
        raise HTTPException(503, "Sandbox access connection is not configured") from None
    return raw


def fetch_access(intent, bearer):
    # Origin is operator configuration, never derived from a client header.
    req = URLRequest(origin() + "/api/paypal/pilot/access/" + str(intent),
                     headers={"Authorization": "Bearer " + bearer, "Accept": "application/json"},
                     method="GET")
    try:
        with build_opener(NoRedirect()).open(req, timeout=8) as result:
            raw = result.read(16385)
            if len(raw) > 16384:
                raise ValueError()
            return json.loads(raw)
    except HTTPError as exc:
        if exc.code in (401, 403, 404):
            raise HTTPException(403, "Sandbox access could not be verified") from None
        raise HTTPException(503, "Sandbox access verification unavailable") from None
    except (URLError, OSError, ValueError, TypeError):
        raise HTTPException(503, "Sandbox access verification unavailable") from None


@router.get("/paid-access-preview/{intent}", include_in_schema=False)
def preview(intent: UUID, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if not enabled():
        raise HTTPException(404, "Not found")
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer ") or not 20 <= len(auth[7:]) <= 8192 or any(
            c.isspace() for c in auth[7:]):
        raise HTTPException(401, "Sign in to your customer account")
    data = fetch_access(intent, auth[7:])
    if (not isinstance(data, dict) or data.get("environment") != "sandbox" or
        data.get("live_access_enabled") is not False or type(data.get("board_access")) is not bool):
        raise HTTPException(503, "Invalid sandbox access response")
    if not data["board_access"]:
        raise HTTPException(403, "No verified sandbox Board Sense access")
    try:
        until = datetime.fromisoformat(data["period_end"].replace("Z", "+00:00"))
        if until.tzinfo is None or until <= datetime.now(timezone.utc):
            raise ValueError()
    except (KeyError, AttributeError, TypeError, ValueError):
        raise HTTPException(403, "Sandbox access has expired or is invalid") from None
    return {"status": "preview_verified", "environment": "sandbox",
            "period_end": until.isoformat(), "analysis_enabled": False}
