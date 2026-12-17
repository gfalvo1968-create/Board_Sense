"""Bounded staging-only upload transport; no retry after uncertain write."""
import json, subprocess, tempfile
from pathlib import Path
from scripts.verify_staging_report_recovery import (BASE, CheckFailure, EndpointFailure, HEX64, MAX_RESPONSE_BYTES, Response, TransportFailure)

class OneCaseAnalysisHTTP:
    """Single initial request and at most one bound same-board confirmation."""
    def __init__(self, ordered_paths):
        self.ordered_paths = tuple(path.resolve(strict=True) for path in ordered_paths)
        if len(self.ordered_paths) != 6 or len(set(self.ordered_paths)) != 6:
            raise CheckFailure("Exactly six distinct input paths required")
        if any(path.suffix.lower() not in (".jpg", ".jpeg") or
               any(char in str(path) for char in ('"', ';', ',', '\r', '\n'))
               for path in self.ordered_paths):
            raise CheckFailure("Unsafe upload path")
        self.calls = 0
        self.pending_case = None

    def analyze(self, receipt, case_id=None):
        if not HEX64.fullmatch(receipt):
            raise CheckFailure("Invalid private receipt")
        if self.calls == 0 and case_id is None:
            pass
        elif self.calls == 1 and case_id is not None and case_id == self.pending_case:
            pass
        else:
            raise CheckFailure("Refusing new analysis or unbound confirmation")
        self.calls += 1 # Count before network IO; never retry an uncertain write.
        with tempfile.TemporaryDirectory(prefix="sr-analysis-headers-") as temp:
            header_path = Path(temp) / "headers"
            cfg = [
                "url = " + json.dumps(BASE + "/analyze-case"),
                'request = "POST"', 'proto = "=https"', 'max-redirs = 0',
                "max-time = 300", "connect-timeout = 15",
                "max-filesize = " + str(MAX_RESPONSE_BYTES),
                "silent", "show-error",
                "dump-header = " + json.dumps(str(header_path)),
                'write-out = "%{http_code}"',
                "header = " + json.dumps("x-board-sense-recovery-receipt: " + receipt),
                'form-string = "item_kind=auto"',
            ]
            if case_id is not None:
                cfg += ["form-string = " + json.dumps("case_id=" + case_id),
                        'form-string = "operator_same_board_confirmation=true"']
            for index, path in enumerate(self.ordered_paths, 1):
                cfg.append("form = " + json.dumps(f"files=@{path};type=image/jpeg;filename=photo-{index}.jpg"))
            try:
                proc = subprocess.run(["curl", "--disable", "--config", "-"],
                                      input="\n".join(cfg).encode(),
                                      capture_output=True, timeout=310, check=False)
            except (OSError, subprocess.TimeoutExpired):
                raise TransportFailure("Analysis transport uncertain; never retry analysis") from None
            if proc.returncode or len(proc.stdout) < 3 or not proc.stdout[-3:].isdigit() or not header_path.exists():
                raise TransportFailure("Analysis transport uncertain; never retry analysis")
            body = proc.stdout[:-3]
            status = int(proc.stdout[-3:])
            if len(body) > MAX_RESPONSE_BYTES:
                raise TransportFailure("Analysis response exceeds bound")
            headers = {}
            for line in header_path.read_text(encoding="iso-8859-1").splitlines():
                if line.startswith("HTTP/"):
                    headers = {}
                elif ":" in line:
                    key, value = line.split(":", 1)
                    headers[key.lower()] = value.strip()
            response = Response(status, headers, body)
        if status != 200:
            raise EndpointFailure(f"Analysis HTTP {status}; do not retry analysis")
        if "no-store" not in headers.get("cache-control", "").lower():
            raise EndpointFailure("Analysis missing private no-store header")
        payload = response.payload()
        if not isinstance(payload, dict):
            raise EndpointFailure("Analysis returned invalid report")
        if (self.calls == 1 and payload.get("mode") == "multi_photo_identity_blocked"
                and payload.get("allowance_consumed") is False):
            import uuid
            candidate = payload.get("case_id")
            try:
                if str(uuid.UUID(candidate)) == candidate:
                    self.pending_case = candidate
            except (ValueError, TypeError, AttributeError):
                pass
        return response, payload


