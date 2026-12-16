"""Server-side bridge for protected temporary report recovery.

Opt-in via the separate recovery feature flag; never store raw uploads.
"""
import base64
import binascii
import copy
from io import BytesIO
import os
import re
from uuid import UUID

from PIL import Image
from routes import case_reservation_client as db
from routes import case_report_recovery as codec
from routes import free_usage_gate as gate

MAX_SEALED_BYTES = codec.MAX_REPORT_BYTES + 32
MAX_RPC_RESPONSE_BYTES = MAX_SEALED_BYTES * 2 + 2048
MAX_BLUEPRINT_BYTES = 4 * 1024 * 1024
_FORBIDDEN_KEYS = {
    "originalimage", "originalphoto", "originalupload", "originalfile",
    "rawimage", "rawphoto", "rawfile", "rawbytes", "uploadbytes", "uploadpath",
    "filepath", "imagepath", "filename", "originalfilename", "uploadedfile",
    "recoveryreceipt", "recoverytoken", "receipthash", "encryptionkey",
}
_PREFIX = "data:image/jpeg;base64,"


class RecoveryRateLimited(RuntimeError):
    """The shared recovery request budget did not admit this lookup."""


def enabled():
    return os.getenv("BOARD_SENSE_REPORT_RECOVERY") == "1"


def _key():
    if not enabled() or os.getenv("BOARD_SENSE_CASE_RESERVATIONS") != "1":
        raise db.ReservationUnavailable("Recovery not configured")
    try:
        return codec.parse_recovery_key(os.getenv("BOARD_SENSE_REPORT_RECOVERY_KEY"))
    except codec.RecoveryCodecError:
        raise db.ReservationUnavailable("Recovery not configured") from None


def _validate_blueprint(blueprint):
    reference = (blueprint.get("available") is False
                 and blueprint.get("delivery_mode") == "inline_reference_no_store")
    if reference:
        if (blueprint.get("component_index") != []
                or type(blueprint.get("marker_count")) is not int
                or blueprint["marker_count"] != 0
                or blueprint.get("board_region_guard") != {"active": True}):
            raise codec.RecoveryCodecError("Unmarked reference preview required")
    elif blueprint.get("available") is not True or blueprint.get("delivery_mode") != "inline_no_store":
        raise codec.RecoveryCodecError("Unapproved blueprint preview")
    value = blueprint.get("image_url")
    if not isinstance(value, str) or not value.startswith(_PREFIX):
        raise codec.RecoveryCodecError("Unapproved blueprint preview")
    encoded = value[len(_PREFIX):]
    if len(encoded) > ((MAX_BLUEPRINT_BYTES + 2) // 3) * 4:
        raise codec.RecoveryCodecError("Blueprint preview too large")
    try:
        blob = base64.b64decode(encoded, validate=True)
        if len(blob) > MAX_BLUEPRINT_BYTES:
            raise ValueError
        with Image.open(BytesIO(blob)) as image:
            if image.format != "JPEG" or max(image.size) > 1200:
                raise ValueError
            coordinates = blueprint.get("coordinate_space")
            if (not isinstance(coordinates, dict)
                    or (coordinates.get("preview_width"), coordinates.get("preview_height")) != image.size):
                raise ValueError
            if reference:
                w, h = coordinates.get("width"), coordinates.get("height")
                if (coordinates.get("kind") != "source_image_pixels"
                        or any(type(n) is not int or not 0 < n <= 1600 for n in (w, h))
                        or image.size != (max(1, round(w * min(1., 1200. / max(w, h)))),
                                          max(1, round(h * min(1., 1200. / max(w, h)))))
                        or image.getexif()):
                    raise ValueError
            image.verify()
    except (ValueError, OSError, binascii.Error, Image.DecompressionBombError):
        raise codec.RecoveryCodecError("Invalid blueprint preview") from None


def _audit(value, *, path=()):
    """Reject unexpected image URLs, binary data and known private upload fields."""
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise codec.RecoveryCodecError("Unexpected report field")
            normalized = re.sub(r"[^a-z0-9]", "", key.lower())
            if normalized in _FORBIDDEN_KEYS:
                raise codec.RecoveryCodecError("Private upload field in report")
            if key == "image_url":
                # Only the two exact generated preview locations are allowed.
                is_view = (len(path) == 3 and path[0] == "views"
                           and isinstance(path[1], int) and path[2] == "board_blueprint")
                is_combined = path == ("combined", "board_blueprint")
                if not (is_view or is_combined):
                    raise codec.RecoveryCodecError("Unexpected image field")
                _validate_blueprint(value)
                continue
            _audit(child, path=path + (key,))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            _audit(child, path=path + (i,))
    elif isinstance(value, str):
        if value.lstrip().lower().startswith("data:"):
            raise codec.RecoveryCodecError("Unexpected embedded data")
    elif value is not None and not isinstance(value, (int, float, bool)):
        raise codec.RecoveryCodecError("Unexpected report data")


def prepare_customer_report(payload):
    """Construct the exact minimized report for delivery and encrypted recovery."""
    if not isinstance(payload, dict) or set(payload) != {
        "status", "mode", "photo_count", "views", "combined"
    }:
        raise codec.RecoveryCodecError("Unexpected report structure")
    if payload.get("status") != "success" or payload.get("mode") != "same_board_multi_photo":
        raise codec.RecoveryCodecError("Only completed board cases qualify")
    views, combined = payload.get("views"), payload.get("combined")
    if (not isinstance(views, list) or not 2 <= len(views) <= 6
            or type(payload.get("photo_count")) is not int or payload["photo_count"] != len(views)
            or not isinstance(combined, dict)
            or (combined.get("same_board_verification") or {}).get("block_reconciliation")):
        raise codec.RecoveryCodecError("Invalid completed report")
    result = copy.deepcopy(payload)
    for i, view in enumerate(result["views"], 1):
        if not isinstance(view, dict) or view.get("view_number") != i:
            raise codec.RecoveryCodecError("Invalid view order")
        view["board"] = f"Photo {i}"
    # The combined result is copied from a winning view, not from an upload.
    n = result["combined"].get("view_number")
    result["combined"]["board"] = f"Photo {n}" if type(n) is int and 1 <= n <= len(views) else "Selected board view"
    result["allowance_consumed"] = True
    _audit(result)
    return result


class RecoverySession:
    """Bound to a validated receipt and the original server-derived visitor."""

    def __init__(self, request, receipt):
        self._key = _key()
        self._digest = codec.receipt_hash(receipt)
        self._visitor = gate._visitor_id(request)

    def require_ready(self):
        if db._boolean_rpc("board_sense_recovery_ready", {}) is not True:
            raise db.ReservationUnavailable("Recovery cleanup unavailable")

    def complete(self, case_id, fingerprint, payload):
        """Seal first; only atomic DB success permits delivery. No legacy fallback."""
        report = prepare_customer_report(payload)
        case = str(UUID(str(case_id)))
        sealed = codec.seal_report(report, key=self._key, visitor_hash=self._visitor,
                                   case_id=case, digest=self._digest)
        if not db._boolean_rpc("complete_board_sense_case_with_report", {
            "p_case_id": case,
            "p_visitor_hash": self._visitor,
            "p_photo_fingerprint": fingerprint,
            "p_limit": gate.DAILY_FREE_BOARD_LIMIT,
            "p_receipt_hash": self._digest,
            "p_sealed_report": "\\x" + sealed.hex(),
        }):
            raise db.ReservationUnavailable("Recovery completion unavailable")
        return report

    def read_internal(self):
        """Rate-limited read only; no analysis allowance or cleanup-health check."""
        rows = db._rpc("read_board_sense_recovery_report_limited", {
            "p_visitor_hash": self._visitor, "p_receipt_hash": self._digest,
        }, max_response_bytes=MAX_RPC_RESPONSE_BYTES)
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            raise db.ReservationUnavailable("Recovery report unavailable")
        row = rows[0]
        if set(row) != {"admitted", "case_id", "sealed_report"} or type(row.get("admitted")) is not bool:
            raise db.ReservationUnavailable("Recovery report unavailable")
        if row["admitted"] is False:
            if row["case_id"] is not None or row["sealed_report"] is not None:
                raise db.ReservationUnavailable("Recovery report unavailable")
            raise RecoveryRateLimited("Recovery request limit reached")
        if row["case_id"] is None and row["sealed_report"] is None:
            return None
        raw = row.get("sealed_report")
        if (not isinstance(raw, str) or not raw.startswith("\\x")
                or len(raw) > 2 + MAX_SEALED_BYTES * 2
                or re.fullmatch(r"[0-9a-f]+", raw[2:]) is None):
            raise db.ReservationUnavailable("Recovery report unavailable")
        try:
            case = str(UUID(str(row.get("case_id"))))
            report = codec.open_report(bytes.fromhex(raw[2:]), key=self._key,
                                       visitor_hash=self._visitor, case_id=case,
                                       digest=self._digest)
            _audit(report)
            return report
        except (ValueError, codec.RecoveryCodecError):
            raise db.ReservationUnavailable("Recovery report unavailable") from None
