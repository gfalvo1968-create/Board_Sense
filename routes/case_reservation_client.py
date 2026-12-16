"""Server-only reservation RPC adapter. Not wired into analysis routes yet."""
import json
import os
from uuid import UUID
from urllib import request as urlrequest

from routes import free_usage_gate as gate


# Only protected report transfer carries megabytes of encrypted JPEG previews.
# Keep all ordinary reservation/allowance calls at five seconds; a report
# transfer gets a bounded longer response window, without retrying its write.
_REPORT_TRANSFER_RPC = {"complete_board_sense_case_with_report", "read_board_sense_recovery_report_limited"}
REPORT_TRANSFER_TIMEOUT_SECONDS = 25


class ReservationUnavailable(RuntimeError):
    """No safe reservation decision could be obtained."""


def _rpc(name, payload, *, max_response_bytes=None):
    # No local fallback: reservations must share one authoritative ledger.
    if (not gate._supabase_ready()
            or not os.getenv("SUPABASE_URL", "").strip()
            or not os.getenv("BOARD_SENSE_VISITOR_SALT", "").strip()):
        raise ReservationUnavailable("Reservation backend not configured")
    try:
        req = urlrequest.Request(
            f"{gate.SUPABASE_URL}/rest/v1/rpc/{name}",
            data=json.dumps(payload).encode("utf-8"),
            headers=gate._supabase_headers(),
            method="POST",
        )
        timeout = REPORT_TRANSFER_TIMEOUT_SECONDS if name in _REPORT_TRANSFER_RPC else 5
        with urlrequest.urlopen(req, timeout=timeout) as response:
            if max_response_bytes is None:
                raw = response.read()
            else:
                raw = response.read(max_response_bytes + 1)
                if len(raw) > max_response_bytes:
                    raise ReservationUnavailable("Reservation response exceeds limit")
            return json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise ReservationUnavailable("Reservation backend unavailable") from exc


def reserve(request, fingerprint, attempt_limit):
    value = _rpc("reserve_board_sense_case", {
        "p_visitor_hash": gate._visitor_id(request),
        "p_photo_fingerprint": fingerprint,
        "p_limit": gate.DAILY_FREE_BOARD_LIMIT,
        "p_attempt_limit": attempt_limit,
    })
    if value is None:
        return None
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ReservationUnavailable("Invalid reservation response") from exc


def _bound(request, case_id, fingerprint):
    return {"p_case_id": str(UUID(str(case_id))),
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


def transition(request, case_id, fingerprint, state):
    if state not in ("awaiting_confirmation", "rejected"):
        raise ValueError("Invalid case transition")
    return _boolean_rpc("transition_board_sense_case", {
        **_bound(request, case_id, fingerprint), "p_target": state})


def complete(request, case_id, fingerprint):
    return _boolean_rpc("complete_board_sense_case", {
        **_bound(request, case_id, fingerprint),
        "p_limit": gate.DAILY_FREE_BOARD_LIMIT})

