"""Small, rate-limited POST recovery route; feature disabled by default."""
import json
import re

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from routes import case_report_recovery_client as recovery
from routes.case_reservation_client import ReservationUnavailable
from routes.case_report_recovery import RecoveryCodecError

router = APIRouter()
MAX_BODY_BYTES = 256


def _response(status, message, headers=None):
    return JSONResponse(status_code=status, content={"status": "recovery_unavailable", "message": message},
                        headers=headers)


def _unique_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate field")
        obj[key] = value
    return obj


@router.post("/recover-case", include_in_schema=False)
async def recover_case(request: Request):
    # Feature off is deliberately indistinguishable from an unavailable report.
    if not recovery.enabled():
        return _response(404, "Recovery report unavailable.")
    # Keep the receipt out of URLs and automatic framework validation errors.
    # The middleware also applies a 256-byte streaming limit.
    if request.url.query or request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        return _response(400, "Invalid recovery request.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY_BYTES:
            return _response(413, "Invalid recovery request.")
        body.extend(chunk)
    try:
        data = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_pairs)
        if (not isinstance(data, dict) or set(data) != {"receipt"}
                or not isinstance(data["receipt"], str)
                or re.fullmatch(r"[0-9a-f]{64}", data["receipt"]) is None):
            raise ValueError("Invalid receipt")
    except (ValueError, UnicodeError, RecursionError):
        return _response(400, "Invalid recovery request.")

    try:
        session = recovery.RecoverySession(request, data["receipt"])
        report = await run_in_threadpool(session.read_internal)
    except recovery.RecoveryRateLimited:
        return _response(429, "Recovery request limit reached. Try again shortly.", {"Retry-After": "60"})
    except (ReservationUnavailable, RecoveryCodecError):
        return _response(503, "Recovery temporarily unavailable. Try again shortly.")
    if report is None:
        return _response(404, "Recovery report unavailable.")
    # Do not claim a new allowance, run analysis, or check cleanup readiness.
    return JSONResponse(content=report)
