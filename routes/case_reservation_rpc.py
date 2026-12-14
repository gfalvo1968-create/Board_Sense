"""Server-only reservation adapter. Not yet wired into analysis routes."""
import json
import os
from uuid import UUID
from urllib import request as urlrequest
from routes import free_usage_gate as gate


class ReservationUnavailable(RuntimeError):
    pass


def _rpc(name, payload):
    if not gate._supabase_ready() or not os.getenv("BOARD_SENSE_VISITOR_SALT", "").strip():
        raise ReservationUnavailable("Reservation backend not configured")
    try:
        req = urlrequest.Request(
            f"{gate.SUPABASE_URL}/rest/v1/rpc/{name}",
            data=json.dumps(payload).encode("utf-8"),
            headers=gate._supabase_headers(), method="POST",
        )
        with urlrequest.urlopen(req, timeout=5) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise ReservationUnavailable("Reservation backend unavailable") from exc


def reserve(request, fingerprint, *, attempt_limit):
    result = _rpc("reserve_board_sense_case", {
        "p_visitor_hash": gate._visitor_id(request),
        "p_photo_fingerprint": fingerprint,
        "p_limit": gate.DAILY_FREE_BOARD_LIMIT,
        "p_attempt_limit": attempt_limit,
    })
    if result is None:
        return None
    try:
        return str(UUID(result))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ReservationUnavailable("Invalid reservation response") from exc


def _bound(request, case_id, fingerprint):
    return {"p_case_id": str(UUID(case_id)),
            "p_visitor_hash": gate._visitor_id(request),
            "p_photo_fingerprint": fingerprint}


def _boolean_rpc(name, payload):
    result = _rpc(name, payload)
    if type(result) is not bool:
        raise ReservationUnavailable("Invalid reservation response")
    return result


def confirm(request, case_id, fingerprint):
    return _boolean_rpc("begin_board_sense_case_confirmation",
                        _bound(request, case_id, fingerprint))


def transition(request, case_id, fingerprint, target):
    if target not in ("awaiting_confirmation", "rejected"):
        raise ValueError("Invalid transition")
    return _boolean_rpc("transition_board_sense_case",
                        dict(_bound(request, case_id, fingerprint), p_target=target))


def complete(request, case_id, fingerprint):
    return _boolean_rpc("complete_board_sense_case",
                        dict(_bound(request, case_id, fingerprint),
                             p_limit=gate.DAILY_FREE_BOARD_LIMIT))
