"""Authenticated, staging-only integrity check; never exposes reference contents."""
import os
import threading
import time
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import JSONResponse
from routes.free_usage_gate import _is_authorized_tester
from routes.recovered_library_loader import read_staging_bucket

router = APIRouter()
_lock = threading.Lock()
_last_attempt = None
_cached = None

def response(data, status=200):
    return JSONResponse(data, status_code=status,
                        headers={"Cache-Control": "private, no-store"})

@router.post("/internal/reference-library/verify", include_in_schema=False)
def verify_reference_library(request: Request):
    global _last_attempt, _cached
    if (os.getenv("RAILWAY_ENVIRONMENT_NAME") != "staging"
            or os.getenv("BOARD_SENSE_ENV", "").lower() == "production"):
        return response({"detail": "Not found"}, 404)
    if not _is_authorized_tester(request):
        return response({"detail": "Authorized tester access required"}, 403)
    if not _lock.acquire(blocking=False):
        return response({"status": "verification_in_progress"}, 409)
    try:
        now = time.monotonic()
        if _last_attempt is not None and now - _last_attempt < 300:
            if _cached is not None:
                return response({**_cached, "cached": True})
            return response({"status": "retry_later"}, 429)
        _last_attempt = now
        _cached = None
        try:
            result = read_staging_bucket(approved_ids=())
            _cached = {"status": "verified", "verified_count": result["verified_count"],
                       "approved_count": result["approved_count"],
                       "recognition_enabled": False}
        except Exception:
            return response({"status": "verification_failed"}, 503)
        return response(_cached)
    finally:
        _lock.release()
