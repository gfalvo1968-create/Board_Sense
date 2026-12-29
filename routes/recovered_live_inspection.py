"""Bounded, opt-in reference evidence for authenticated staging cases."""
import os
import hashlib
import threading
import time
import cv2
from routes.recovered_dual_review import prepare_dual_review

_lock = threading.Lock()
_review = None
_case = None
_last_load = None

def staging_enabled():
    return (os.getenv("RAILWAY_ENVIRONMENT_NAME") == "staging"
            and os.getenv("BOARD_SENSE_ENV", "").lower() != "production")

def inspect_case(paths):
    global _review, _case, _last_load
    base = {"inspection_only": True, "identity_authority": False,
            "grade_authority": False, "search_complete": False}
    if not staging_enabled():
        return {**base, "status": "unavailable"}
    if not 2 <= len(paths) <= 6:
        return {**base, "status": "invalid_view_count"}
    if not _lock.acquire(blocking=False):
        return {**base, "status": "busy"}
    try:
        if _review is None:
            now = time.monotonic()
            if _last_load is not None and now - _last_load < 300:
                return {**base, "status": "retry_later"}
            _last_load = now
            try:
                case, count, review = prepare_dual_review()
                if count != 325:
                    raise ValueError("Unexpected library size")
                _case, _review = case, review
            except Exception:
                return {**base, "status": "reference_load_failed"}
        views = []
        for i, path in enumerate(paths, 1):
            try:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
                if image is None:
                    raise ValueError("Unreadable view")
                evidence = _review.inspect(image, digest)
                views.append({"view_number": i, **evidence})
            except Exception:
                views.append({"view_number": i, "status": "unresolved", **base})
        from routes.recovered_reference_consistency import summarize_reference_evidence
        result = {**base, "status": "inspection_complete",
                  "reference_case_id": _case["case_id"], "views": views}
        result["consistency"] = summarize_reference_evidence(result, len(paths))
        return result
    finally:
        _lock.release()
