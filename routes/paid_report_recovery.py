"""Disabled-by-default sandbox report recovery. Never stores the plaintext at the market service."""
import base64
import binascii
import hashlib
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener
from uuid import UUID, uuid4

from routes import case_report_recovery_client as preparation
from routes import case_report_recovery as codec
from routes import paid_case_lifecycle as lifecycle
from routes.paid_access_preview import enabled, origin, NoRedirect

MAX_SEALED = 16 * 1024 * 1024 + 32
MAX_RESPONSE = ((MAX_SEALED + 2) // 3) * 4 + 1024


def exchange(request, intent, case_id, action, data):
    if not enabled() or os.getenv("BOARD_SENSE_PAID_RECOVERY_PILOT") != "1":
        raise lifecycle.PaidCaseUnavailable("Paid recovery pilot disabled")
    secret = os.getenv("BOARD_SENSE_PAID_BRIDGE_SECRET", "")
    auth = request.headers.get("authorization", "")
    if len(secret) < 32 or not auth.startswith("Bearer ") or not 20 <= len(auth[7:]) <= 8192 or any(c.isspace() for c in auth[7:]):
        raise lifecycle.PaidCaseDenied("Verified account and bridge required")
    path = f"/api/paypal/pilot/report/{UUID(str(intent))}/{UUID(str(case_id))}/{action}"
    body = json.dumps(data, separators=(",", ":")).encode()
    stamp, nonce = str(int(time.time())), str(uuid4())
    headers = {"Authorization": auth, "Content-Type": "application/json",
        "X-Bridge-Time": stamp, "X-Bridge-Nonce": nonce,
        "X-Bridge-Signature": lifecycle.signature(secret, "POST", path, stamp, nonce, body)}
    try:
        with build_opener(NoRedirect()).open(Request(origin()+path, data=body, headers=headers, method="POST"), timeout=40) as response:
            raw = response.read(MAX_RESPONSE+1)
            if len(raw) > MAX_RESPONSE:
                raise ValueError()
            result = json.loads(raw)
    except HTTPError as exc:
        if exc.code in (401, 403, 404, 409, 429):
            raise lifecycle.PaidCaseDenied("Report request denied") from None
        raise lifecycle.PaidCaseUnavailable("Report service unavailable") from None
    except (URLError, OSError, ValueError, TypeError):
        raise lifecycle.PaidCaseUnavailable("Report service unavailable") from None
    if not isinstance(result, dict) or result.get("environment") != "sandbox" or result.get("live_access_enabled") is not False or result.get("case_id") != str(case_id):
        raise lifecycle.PaidCaseUnavailable("Invalid report response")
    return result


class PaidReportSession:
    """Caller must retain the random receipt securely before starting the case."""
    def __init__(self, request, intent, case_id, fingerprint, receipt):
        self.request, self.intent, self.case_id = request, str(UUID(str(intent))), str(UUID(str(case_id)))
        self.fingerprint = fingerprint
        self.digest = codec.receipt_hash(receipt)
        self.binding = hashlib.sha256(UUID(self.intent).bytes).hexdigest()[:32]
        self.key = codec.parse_recovery_key(os.getenv("BOARD_SENSE_REPORT_RECOVERY_KEY"))

    def data(self):
        return {"fingerprint": self.fingerprint, "receipt_hash": self.digest}

    def finish(self, payload):
        report = preparation.prepare_customer_report(payload)
        sealed = codec.seal_report(report, key=self.key, visitor_hash=self.binding,
                                   case_id=self.case_id, digest=self.digest)
        data = dict(self.data(), sealed_report=base64.b64encode(sealed).decode())
        result = exchange(self.request, self.intent, self.case_id, "finish", data)
        if result.get("state") != "completed":
            raise lifecycle.PaidCaseUnavailable("Completion unconfirmed")
        # Read the stored copy even on a retry, so delivery always matches recovery.
        return self.recover()

    def recover(self):
        result = exchange(self.request, self.intent, self.case_id, "recover", self.data())
        try:
            value = result["sealed_report"]
            if not isinstance(value, str) or len(value) > ((MAX_SEALED+2)//3)*4:
                raise ValueError()
            sealed = base64.b64decode(value, validate=True)
            report = codec.open_report(sealed, key=self.key, visitor_hash=self.binding,
                                       case_id=self.case_id, digest=self.digest)
            preparation._audit(report)
            return report
        except (KeyError, TypeError, ValueError, binascii.Error):
            raise lifecycle.PaidCaseUnavailable("Report authentication failed") from None
