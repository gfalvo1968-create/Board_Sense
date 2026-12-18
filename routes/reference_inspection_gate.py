"""Explicit isolated-staging capability; disabled unless configured server-side."""
import os
from routes import free_usage_gate as gate


def staging_enabled():
    return (
        os.getenv("BOARD_SENSE_REFERENCE_INSPECTION") == "1"
        and os.getenv("RAILWAY_ENVIRONMENT_NAME") == "staging"
        and os.getenv("BOARD_SENSE_ENV", "").lower() == "staging"
    )


def rejection_status(request):
    if not staging_enabled():
        return 404
    if not gate._is_authorized_tester(request):
        return 403
    return None


def unavailable_evidence():
    return {"status": "unavailable", "inspection_only": True,
            "identity_authority": False, "grade_authority": False,
            "search_complete": False}
