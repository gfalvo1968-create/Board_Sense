"""Internal codec for temporary completed-report recovery (not a storage API).

Only pass an audited customer-facing report; never pass original upload bytes.
The encryption key must be separately configured on the server, never in the DB.
"""
import hashlib
import json
import os
import re
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAX_REPORT_BYTES = 16 * 1024 * 1024
_VERSION = b"SRF1"
_NONCE_BYTES = 12


class RecoveryCodecError(ValueError):
    """Invalid recovery input or unavailable encrypted report."""


def receipt_hash(receipt):
    """Accept a browser-generated 256-bit random receipt, not an identifier."""
    if not isinstance(receipt, str) or re.fullmatch(r"[0-9a-f]{64}", receipt) is None:
        raise RecoveryCodecError("Invalid recovery receipt")
    return hashlib.sha256(bytes.fromhex(receipt)).hexdigest()


def _aad(visitor_hash, case_id, digest):
    if (not isinstance(visitor_hash, str) or re.fullmatch(r"[0-9a-f]{32}", visitor_hash) is None
            or not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None):
        raise RecoveryCodecError("Invalid report binding")
    try:
        case = UUID(str(case_id))
    except (ValueError, AttributeError, TypeError):
        raise RecoveryCodecError("Invalid report binding") from None
    return _VERSION + bytes.fromhex(visitor_hash) + case.bytes + bytes.fromhex(digest)


def parse_recovery_key(value):
    """Require a separately installed 32-byte key, represented as 64 hex digits."""
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise RecoveryCodecError("Report recovery key not configured")
    return bytes.fromhex(value)


def _cipher(key):
    if not isinstance(key, bytes) or len(key) != 32:
        raise RecoveryCodecError("Report recovery key not configured")
    return AESGCM(key)


def seal_report(report, *, key, visitor_hash, case_id, digest):
    """Encrypt a completed report with a fresh nonce and authenticated binding."""
    aad = _aad(visitor_hash, case_id, digest)
    cipher = _cipher(key)
    if (not isinstance(report, dict) or report.get("status") != "success"
            or report.get("mode") != "same_board_multi_photo"
            or report.get("allowance_consumed") is not True):
        raise RecoveryCodecError("Only completed reports can be recovered")
    try:
        plain = json.dumps(report, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise RecoveryCodecError("Invalid report") from None
    if len(plain) > MAX_REPORT_BYTES:
        raise RecoveryCodecError("Report exceeds storage limit")
    nonce = os.urandom(_NONCE_BYTES)
    return _VERSION + nonce + cipher.encrypt(nonce, plain, aad)


def open_report(sealed, *, key, visitor_hash, case_id, digest):
    """Authenticate every byte and the visitor/case/receipt binding before decoding."""
    aad = _aad(visitor_hash, case_id, digest)
    cipher = _cipher(key)
    offset = len(_VERSION) + _NONCE_BYTES
    if (not isinstance(sealed, bytes) or not sealed.startswith(_VERSION)
            or not offset + 16 <= len(sealed) <= offset + 16 + MAX_REPORT_BYTES):
        raise RecoveryCodecError("Report unavailable")
    try:
        plain = cipher.decrypt(sealed[len(_VERSION):offset], sealed[offset:], aad)
        report = json.loads(plain)
    except (InvalidTag, ValueError, UnicodeError, RecursionError):
        raise RecoveryCodecError("Report unavailable") from None
    if (not isinstance(report, dict) or report.get("status") != "success"
            or report.get("mode") != "same_board_multi_photo"
            or report.get("allowance_consumed") is not True):
        raise RecoveryCodecError("Report unavailable")
    return report
