"""Authenticated, staging-only integrity check; never exposes reference contents."""
import os
import threading
import time
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import JSONResponse
from routes.reference_inspection_gate import rejection_status
from routes.origin_security import trusted_cloudflare_proxy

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
    rejection = rejection_status(request)
    if rejection is not None:
        return response({"detail": "Reference verification unavailable"}, rejection)
    if os.getenv("BOARD_SENSE_ORIGIN_KEY", "").strip() and not trusted_cloudflare_proxy(request):
        return response({"detail": "Reference verification unavailable"}, 403)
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
            from routes.recovered_library_loader import read_staging_bucket
            result = read_staging_bucket(approved_ids=())
            _cached = {"status": "verified", "verified_count": result["verified_count"],
                       "approved_count": result["approved_count"],
                       "recognition_enabled": False}
        except Exception:
            return response({"status": "verification_failed"}, 503)
        return response(_cached)
    finally:
        _lock.release()

