"""Read-only, staging-only recovery verifier.

Use an existing receipt from the same visitor and the independent original report
SHA-256. No analysis endpoint, uploads, reservation calls, ledger edits, or
limit changes. The receipt is accepted via stdin/getpass, never a CLI argument,
environment variable, Git file, or log. Report bytes stay in process memory.
"""
import argparse
import base64
import hashlib
import hmac
from io import BytesIO
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
from dataclasses import dataclass

from PIL import Image

BASE = "https://boardsensestaging-staging.up.railway.app"
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
HEX32 = re.compile(r"[0-9a-f]{32}\Z")
MAX_RESPONSE_BYTES = 16 * 1024 * 1024 + 4096
MARKER_COUNTS = (8, 0, 0, 4, 5, 0)


class CheckFailure(RuntimeError):
    """Sanitized checker failure. Never embed response bodies or secrets."""


class TransportFailure(CheckFailure):
    """The request did not yield a valid HTTP response."""


class EndpointFailure(CheckFailure):
    """The staging endpoint returned a non-success status or invalid report."""


class EvidenceMismatch(CheckFailure):
    """Retrieved evidence did not match independent evidence."""


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict
    body: bytes

    def payload(self):
        try:
            return json.loads(self.body)
        except (ValueError, UnicodeError):
            raise EndpointFailure("Endpoint response was not valid JSON") from None


@dataclass(frozen=True)
class Allowance:
    visitor_id: str
    day_utc: str
    used_today: int
    limit: int
    remaining: int


class StagingRecoveryHTTP:
    """Deliberately exposes only GET /free-usage and POST /recover-case."""
    def _request(self, method, path, *, receipt=None):
        if (method, path) not in {("GET", "/free-usage"), ("POST", "/recover-case")}:
            raise CheckFailure("Forbidden verifier request")
        if method == "POST" and not isinstance(receipt, str):
            raise CheckFailure("Receipt required")
        if method == "GET" and receipt is not None:
            raise CheckFailure("Receipt not allowed on usage request")
        # curl config is streamed over stdin; report is captured in memory only.
        # Temporary header file contains response headers, never request body.
        with tempfile.TemporaryDirectory(prefix="sr-recovery-headers-") as temp:
            header_file = Path(temp) / "headers"
            config = [
                "url = " + json.dumps(BASE + path),
                "request = " + json.dumps(method),
                "proto = \"=https\"",
                "max-redirs = 0",
                "max-time = 45",
                "connect-timeout = 10",
                "max-filesize = " + str(MAX_RESPONSE_BYTES),
                "silent", "show-error",
                "dump-header = " + json.dumps(str(header_file)),
                "write-out = \"%{http_code}\"",
            ]
            if method == "POST":
                config += ["header = \"Content-Type: application/json\"",
                           "data = " + json.dumps(json.dumps({"receipt": receipt},
                                                              separators=(",", ":")))]
            try:
                run = subprocess.run(["curl", "--disable", "--config", "-"],
                                     input="\n".join(config).encode("utf-8"),
                                     capture_output=True, timeout=50, check=False)
            except (OSError, subprocess.TimeoutExpired):
                raise TransportFailure("Staging transport did not complete") from None
            if run.returncode or len(run.stdout) < 3:
                raise TransportFailure("Staging transport did not complete")
            raw, status_text = run.stdout[:-3], run.stdout[-3:]
            if len(raw) > MAX_RESPONSE_BYTES or not status_text.isdigit():
                raise TransportFailure("Invalid staging transport response")
            status = int(status_text)
            if not 100 <= status <= 599 or not header_file.exists():
                raise TransportFailure("Missing staging HTTP response")
            headers = {}
            for line in header_file.read_text(encoding="iso-8859-1").splitlines():
                if line.startswith("HTTP/"):
                    headers = {}
                elif ":" in line:
                    key, value = line.split(":", 1)
                    headers[key.lower()] = value.strip()
            return Response(status, headers, raw)

    def allowance(self):
        response = self._request("GET", "/free-usage")
        if response.status != 200:
            raise EndpointFailure(f"Allowance endpoint returned HTTP {response.status}")
        try:
            usage = response.payload()["free_usage"]
            value = Allowance(**{field: usage[field] for field in Allowance.__dataclass_fields__})
        except (KeyError, TypeError):
            raise EndpointFailure("Allowance response missing required fields") from None
        if (not isinstance(value.visitor_id, str) or not HEX32.fullmatch(value.visitor_id)
                or not isinstance(value.day_utc, str)
                or not all(type(n) is int and n >= 0
                           for n in (value.used_today, value.limit, value.remaining))
                or value.remaining != max(0, value.limit - value.used_today)):
            raise EndpointFailure("Invalid allowance snapshot")
        return value

    def recover(self, receipt):
        return self._request("POST", "/recover-case", receipt=receipt)


def report_sha256(report):
    """Same canonical JSON method used to record the original report digest."""
    return hashlib.sha256(json.dumps(report, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


def verify_six_previews(report):
    """Test 130 contract: four proven maps, two unmarked references."""
    if (not isinstance(report, dict) or report.get("status") != "success"
            or report.get("mode") != "same_board_multi_photo"
            or report.get("allowance_consumed") is not True
            or report.get("photo_count") != 6
            or not isinstance(report.get("views"), list) or len(report["views"]) != 6):
        raise EvidenceMismatch("Recovered report does not have the six-view contract")
    counts = []
    for i, view in enumerate(report["views"], 1):
        try:
            bp = view["board_blueprint"]
            coordinates = bp["coordinate_space"]
            items = bp["component_index"]
            is_reference = i in (3, 6)
            if (view["view_number"] != i or view["board"] != f"Photo {i}"
                    or bp["available"] is not (not is_reference)
                    or bp["delivery_mode"] != ("inline_reference_no_store" if is_reference else "inline_no_store")
                    or not isinstance(items, list) or len(items) != MARKER_COUNTS[i-1]
                    or (coordinates["width"], coordinates["height"],
                        coordinates["preview_width"], coordinates["preview_height"]) != (1200, 1600, 900, 1200)
                    or (is_reference and (items or bp["marker_count"] != 0))):
                raise EvidenceMismatch(f"Photo {i} metadata differs")
            inline = bp["image_url"]
            prefix = "data:image/jpeg;base64,"
            if not isinstance(inline, str) or not inline.startswith(prefix):
                raise EvidenceMismatch(f"Photo {i} missing JPEG")
            blob = base64.b64decode(inline[len(prefix):], validate=True)
            with Image.open(BytesIO(blob)) as image:
                if image.format != "JPEG" or image.size != (900, 1200):
                    raise EvidenceMismatch(f"Photo {i} orientation or dimensions differ")
                image.verify()
            counts.append((i, hashlib.sha256(blob).hexdigest(), len(items)))
        except (KeyError, TypeError, ValueError, OSError, AttributeError, IndexError):
            raise EvidenceMismatch(f"Photo {i} has invalid metadata or JPEG") from None
    return tuple(counts)


def _check_private(response):
    if "no-store" not in response.headers.get("cache-control", "").lower():
        raise EndpointFailure("Recovery response missing private no-store header")


def _check_allowance_unchanged(before, after):
    if before != after:
        raise EvidenceMismatch("Allowance snapshot changed during check (or visitor/UTC day changed)")


def verify_existing_report(http_client, receipt, expected_sha256, expected_visitor):
    """Recover twice with the original receipt, not a newly generated one.

    After the first successful recovery, compare the canonical digest and all
    six preview contracts. Finally read allowance even if an assertion fails.
    No caller-side exception can shadow the HTTP transport with preview data.
    """
    if not isinstance(receipt, str) or not HEX64.fullmatch(receipt):
        raise CheckFailure("Original 64-character receipt required")
    if not isinstance(expected_sha256, str) or not HEX64.fullmatch(expected_sha256):
        raise CheckFailure("Independent original report digest required")
    if not isinstance(expected_visitor, str) or not HEX32.fullmatch(expected_visitor):
        raise CheckFailure("Original visitor identifier required")
    before = http_client.allowance()
    if before.visitor_id != expected_visitor:
        raise EvidenceMismatch("Current visitor does not match original report visitor")
    # Preserve the independently observed digest, never set it from recovery.
    recovered_digests = []
    first_preview_evidence = None
    try:
        for _ in range(2):
            response = http_client.recover(receipt)
            _check_private(response)
            if response.status != 200:
                raise EndpointFailure(f"Recovery returned HTTP {response.status}")
            report = response.payload()
            actual = report_sha256(report)
            if not hmac.compare_digest(actual, expected_sha256):
                raise EvidenceMismatch("Recovered report differs from original recorded SHA-256")
            preview_evidence = verify_six_previews(report)
            if first_preview_evidence is None:
                first_preview_evidence = preview_evidence
            elif preview_evidence != first_preview_evidence:
                raise EvidenceMismatch("Recovered JPEG evidence differs between reads")
            recovered_digests.append(actual)
    finally:
        after = http_client.allowance()
        _check_allowance_unchanged(before, after)
    return {"result": "exact_recovery", "report_sha256": expected_sha256,
            "recoveries": len(recovered_digests), "preview_count": len(first_preview_evidence),
            "marker_counts": [row[2] for row in first_preview_evidence],
            "used_before": before.used_today, "used_after": after.used_today,
            "limit": after.limit, "remaining": after.remaining, "day_utc": after.day_utc}


def probe_only(http_client):
    """Negative live transport checks only; never label as report recovery."""
    before = http_client.allowance()
    try:
        malformed = http_client.recover("bad")
        _check_private(malformed)
        if malformed.status != 400:
            raise EndpointFailure(f"Malformed receipt returned HTTP {malformed.status}")
        unknown = http_client.recover(secrets.token_hex(32))
        _check_private(unknown)
        if unknown.status != 404:
            raise EndpointFailure(f"Unknown receipt returned HTTP {unknown.status}")
    finally:
        after = http_client.allowance()
        _check_allowance_unchanged(before, after)
    return {"result": "negative_live_probes_only", "malformed_status": 400,
            "unknown_status": 404, "used_before": before.used_today,
            "used_after": after.used_today, "limit": after.limit,
            "remaining": after.remaining, "day_utc": after.day_utc}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe-only", action="store_true")
    parser.add_argument("--expected-sha256")
    parser.add_argument("--expected-visitor")
    args = parser.parse_args()
    http_client = StagingRecoveryHTTP()
    try:
        if args.probe_only:
            if args.expected_sha256 or args.expected_visitor:
                parser.error("Probe mode cannot verify an original report")
            result = probe_only(http_client)
        else:
            if not args.expected_sha256 or not args.expected_visitor:
                parser.error("Original report digest and visitor are required")
            # Avoid terminal echo, argv, persistent storage or stdout logging.
            if sys.stdin.isatty():
                from getpass import getpass
                receipt = getpass("Original receipt (not logged): ")
            else:
                receipt = sys.stdin.readline(66).rstrip("\r\n")
            result = verify_existing_report(http_client, receipt, args.expected_sha256,
                                            args.expected_visitor)
        print(json.dumps(result, sort_keys=True))
        return 0
    except CheckFailure as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
