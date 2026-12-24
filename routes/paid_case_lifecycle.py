"""Isolated staging pilot client. Not connected to public analysis or recovery."""
import hashlib
import hmac
import json
import os
import time
from contextlib import AbstractContextManager
from urllib.error import HTTPError, URLError
from urllib.request import Request as URLRequest, build_opener
from uuid import UUID, uuid4

from routes.paid_access_preview import NoRedirect, enabled, origin


class PaidCaseUnavailable(RuntimeError):
    pass


class PaidCaseDenied(RuntimeError):
    pass


def signature(secret, method, path, timestamp, nonce, body):
    message = "\n".join((method, path, timestamp, nonce, hashlib.sha256(body).hexdigest()))
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def call(request, intent, case_id, fingerprint, action):
    if not enabled() or os.getenv("BOARD_SENSE_PAID_LIFECYCLE_PILOT") != "1":
        raise PaidCaseUnavailable("Paid lifecycle pilot is disabled")
    secret = os.getenv("BOARD_SENSE_PAID_BRIDGE_SECRET", "")
    auth = request.headers.get("authorization", "")
    if len(secret) < 32 or not auth.startswith("Bearer ") or not 20 <= len(auth[7:]) <= 8192 or any(
        c.isspace() for c in auth[7:]):
        raise PaidCaseDenied("Verified account and bridge configuration required")
    if action not in {"reserve", "pause", "confirm", "complete", "reject"}:
        raise ValueError("Invalid action")
    path = "/api/paypal/pilot/lifecycle/" + str(UUID(str(intent))) + "/" + str(UUID(str(case_id))) + "/" + action
    body = json.dumps({"fingerprint": fingerprint}, separators=(",", ":")).encode()
    stamp, nonce = str(int(time.time())), str(uuid4())
    headers = {"Authorization": auth, "Content-Type": "application/json",
        "X-Bridge-Time": stamp, "X-Bridge-Nonce": nonce,
        "X-Bridge-Signature": signature(secret, "POST", path, stamp, nonce, body)}
    try:
        url = origin() + path
        with build_opener(NoRedirect()).open(URLRequest(url, data=body, headers=headers, method="POST"), timeout=40) as response:
            raw = response.read(4097)
            if len(raw) > 4096:
                raise ValueError()
            result = json.loads(raw)
    except HTTPError as exc:
        if exc.code in (401, 403, 404, 409, 429):
            raise PaidCaseDenied("Paid case request denied") from None
        raise PaidCaseUnavailable("Paid case service unavailable") from None
    except (URLError, OSError, ValueError, TypeError):
        raise PaidCaseUnavailable("Paid case service unavailable") from None
    if (not isinstance(result, dict) or result.get("environment") != "sandbox" or
        result.get("live_access_enabled") is not False or result.get("case_id") != str(case_id) or
        result.get("state") not in {"reserved", "awaiting", "confirmed", "completed", "rejected"}):
        raise PaidCaseUnavailable("Invalid paid case response")
    return result["state"]


class PaidCaseReview(AbstractContextManager):
    """Review lifecycle only. A completed case must never be analyzed again."""
    def __init__(self, request, intent, fingerprint, *, case_id=None, confirmed=False, new_case_id=None):
        self.request, self.intent, self.fingerprint = request, intent, fingerprint
        if case_id and new_case_id:
            raise ValueError("Conflicting case identifiers")
        self.case_id = str(UUID(str(case_id or new_case_id))) if (case_id or new_case_id) else str(uuid4())
        self.existing, self.confirmed, self.active = bool(case_id), confirmed, False

    def transition(self, action):
        return call(self.request, self.intent, self.case_id, self.fingerprint, action)

    def __enter__(self):
        if self.existing != self.confirmed:
            raise PaidCaseDenied("Existing cases require explicit confirmation")
        state = self.transition("confirm" if self.existing else "reserve")
        if state != ("confirmed" if self.existing else "reserved"):
            raise PaidCaseDenied("Case is not available for analysis")
        self.active = True
        return self

    def pause(self):
        if not self.active or self.existing:
            raise PaidCaseDenied("Case cannot be paused")
        if self.transition("pause") != "awaiting":
            raise PaidCaseUnavailable("Invalid pause response")
        self.active = False
        return self.case_id

    def complete(self):
        if not self.active:
            raise PaidCaseDenied("No active case")
        if self.transition("complete") != "completed":
            raise PaidCaseUnavailable("Invalid completion response")
        self.active = False

    def complete_with_recovery(self, session, payload):
        if (not self.active or session.case_id != self.case_id or
            session.intent != str(self.intent) or session.fingerprint != self.fingerprint or
            session.request is not self.request):
            raise PaidCaseDenied("Report session does not match active case")
        report = session.finish(payload)
        self.active = False
        return report

    def __exit__(self, exc_type, exc, traceback):
        if self.active:
            try:
                self.transition("reject")
            except (PaidCaseDenied, PaidCaseUnavailable):
                pass  # The server-side hold expires if cleanup cannot be confirmed.
            self.active = False
        return False
