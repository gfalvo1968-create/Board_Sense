"""Bounded, opt-in reference evidence for authenticated staging cases."""
import hashlib
import threading
import time
import cv2
from routes.recovered_dual_review import prepare_dual_review

_lock = threading.Lock()
_review = None
_last_load = None

from routes.reference_inspection_gate import staging_enabled

def inspect_case(paths):
    global _review, _last_load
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
                _, count, review = prepare_dual_review()
                if count != 325:
                    raise ValueError("Unexpected library size")
                _review = review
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
                # Keep private reference identifiers and archive metadata server-side.
                perspective = evidence.get("perspective", {})
                candidates = [{k: c[k] for k in ("inliers", "ratio", "coverage") if k in c}
                              for c in perspective.get("candidates", [])[:6]]
                views.append({"view_number": i,
                              "perspective": {"status": perspective.get("status"),
                                              "candidates": candidates},
                              "original": {"status": evidence.get("original", {}).get("status")},
                              **base})
            except Exception:
                views.append({"view_number": i, "status": "unresolved", **base})
        from routes.recovered_reference_consistency import summarize_reference_evidence
        result = {**base, "status": "inspection_complete",
                  "views": views}
        result["consistency"] = summarize_reference_evidence(result, len(paths))
        return result
    finally:
        _lock.release()

