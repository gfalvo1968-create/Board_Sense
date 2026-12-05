"""Review candidate. Not called by API routes; no live allowance bypass.

Use the SAME isolated persistent ledger for normal daily accounting and
corrections. Never connect to the current production Supabase project.
"""
from datetime import date, datetime, timezone
from hashlib import sha256
import hmac
import json
import os
import re
import secrets
from urllib import request as urlrequest
from uuid import uuid4

from routes import free_usage_gate as gate
from routes.correction_policy import plan_correction

_PRODUCTION_URL = "https://plcecfxejriiorzwqbfc.supabase.co"
_URL = re.compile(r"https://[a-z0-9]{20}\.supabase\.co")
_RECEIPT = re.compile(r"[A-Za-z0-9_-]{43}")
_VISITOR = re.compile(r"[0-9a-f]{32}")
_MAX_REPLY = 4096


class CorrectionUnavailable(RuntimeError):
    """No secrets, filenames or raw server errors in public messages."""


class _NoRedirect(urlrequest.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def enabled():
    url = os.getenv("BOARD_SENSE_CORRECTION_ISOLATED_URL", "")
    return bool(
        os.getenv("BOARD_SENSE_CORRECTION_REVIEW_ENABLED") == "true"
        and os.getenv("RAILWAY_ENVIRONMENT_NAME") == "staging"
        and os.getenv("BOARD_SENSE_ENV", "").lower() != "production"
        and _URL.fullmatch(url) and url != _PRODUCTION_URL
        and os.getenv("SUPABASE_URL", "").rstrip("/") == url == gate.SUPABASE_URL
        and gate._supabase_ready() and gate.DAILY_FREE_BOARD_LIMIT == 1
        and len(os.getenv("BOARD_SENSE_VISITOR_SALT", "")) >= 32
        and len(os.getenv("BOARD_SENSE_CORRECTION_BINDING_KEY", "")) >= 32
    )


def _rpc(name, payload):
    if not enabled():
        raise CorrectionUnavailable("Correction review unavailable")
    if name not in ("reserve_board_correction_case", "issue_board_correction_receipt",
                    "redeem_board_correction_receipt"):
        raise CorrectionUnavailable("Unknown correction operation")
    try:
        req = urlrequest.Request(
            gate.SUPABASE_URL + "/rest/v1/rpc/" + name,
            data=json.dumps(payload).encode("utf-8"),
            headers=gate._supabase_headers(), method="POST")
        with urlrequest.build_opener(_NoRedirect()).open(req, timeout=5) as response:
            raw = response.read(_MAX_REPLY + 1)
        if len(raw) > _MAX_REPLY:
            raise ValueError("Oversized response")
        return json.loads(raw)
    except Exception:
        raise CorrectionUnavailable("Correction ledger unavailable") from None


def bind_views(paths):
    if not enabled() or not 2 <= len(paths) <= 6:
        raise CorrectionUnavailable("Correction binding unavailable")
    key = os.environ["BOARD_SENSE_CORRECTION_BINDING_KEY"].encode("utf-8")
    digests = []
    for path in paths:
        mac = hmac.new(key, b"board-correction-v1\0", sha256)
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(65536), b""):
                mac.update(chunk)
        digests.append(mac.hexdigest())
    return digests


def reserve(visitor):
    """Reserve normal daily allowance AND original case atomically."""
    if not isinstance(visitor, str) or not _VISITOR.fullmatch(visitor):
        raise CorrectionUnavailable("Invalid visitor binding")
    claim = str(uuid4())
    reply = _rpc("reserve_board_correction_case",
                 {"p_visitor_hash": visitor, "p_claim_id": claim})
    if not isinstance(reply, list) or len(reply) != 1 or not isinstance(reply[0], dict):
        raise CorrectionUnavailable("Invalid reserve response")
    row = reply[0]
    allowed, used, day = row.get("allowed"), row.get("used_today"), row.get("claim_day")
    if type(allowed) is not bool or type(used) is not int or used != 1:
        raise CorrectionUnavailable("Invalid reserve response")
    try:
        if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day:
            raise ValueError("Invalid date")
    except ValueError:
        raise CorrectionUnavailable("Invalid claim date") from None
    return gate.GateDecision(allowed, visitor, used, 1, 0, day,
                             "recorded" if allowed else "daily_free_board_limit_reached"), claim if allowed else None


def issue(*, claim_id, visitor, identity, view_digests, view_modes, already_retried=False):
    """Call only with server-owned original claim and actual screening outcome."""
    plan = plan_correction(identity=identity, view_digests=view_digests,
                           view_modes=view_modes, already_retried=already_retried)
    if not plan or not claim_id:
        return None
    receipt = secrets.token_urlsafe(32)
    expiry = _rpc("issue_board_correction_receipt", {
        "p_claim_id": claim_id, "p_visitor_hash": visitor,
        "p_receipt_digest": sha256(receipt.encode("ascii")).hexdigest(),
        "p_retained": list(plan.retained), "p_rejected": list(plan.rejected)})
    if expiry is None:
        return None
    try:
        if not isinstance(expiry, str):
            raise ValueError("Invalid expiry")
        dt = datetime.fromisoformat(expiry.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        if dt.tzinfo is None or not 0 < (dt-now).total_seconds() <= 1800:
            raise ValueError("Invalid expiry")
        if (dt.astimezone(timezone.utc).date()-now.date()).days not in (0,1):
            raise ValueError("Invalid day")
    except (ValueError, TypeError):
        raise CorrectionUnavailable("Invalid receipt expiry") from None
    return {"receipt": receipt, "expires_at": expiry}


def redeem(*, visitor, receipt, submitted):
    if not isinstance(receipt, str) or not _RECEIPT.fullmatch(receipt):
        return False
    result = _rpc("redeem_board_correction_receipt", {
        "p_visitor_hash": visitor, "p_receipt_digest": sha256(receipt.encode("ascii")).hexdigest(),
        "p_submitted": list(submitted)})
    if type(result) is not bool:
        raise CorrectionUnavailable("Invalid redemption response")
    return result
