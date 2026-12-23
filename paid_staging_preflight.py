"""Offline configuration check. Reads environment only, never contacts a service."""
import os
import re
from pathlib import Path
from urllib.parse import urlsplit


def check(env, role):
    errors = []
    if role not in ("board", "market"):
        return ["Role must be board or market"]
    if env.get("BOARD_SENSE_PAID_LIFECYCLE_PILOT") != "1" or env.get("BOARD_SENSE_PAID_RECOVERY_PILOT") != "1":
        errors.append("Both sandbox pilot flags must be enabled")
    if len(env.get("BOARD_SENSE_PAID_BRIDGE_SECRET", "")) < 32:
        errors.append("Bridge secret missing or too short")
    if role == "board":
        if env.get("BOARD_SENSE_ENV", "").lower() != "staging" or env.get("RAILWAY_ENVIRONMENT_NAME", "").lower() != "staging":
            errors.append("Board must be in staging")
        if env.get("BOARD_SENSE_PAID_REVIEW") != "1":
            errors.append("Paid review flag required")
        if not re.fullmatch(r"[a-f0-9]{64}", env.get("BOARD_SENSE_REPORT_RECOVERY_KEY", "")):
            errors.append("Report key missing or invalid")
        try:
            url = urlsplit(env.get("SCRAPRADAR_PILOT_ORIGIN", ""))
            if url.scheme != "https" or not url.hostname or url.username or url.password or url.port not in (None, 443) or url.path not in ("", "/") or url.query or url.fragment:
                raise ValueError()
        except ValueError:
            errors.append("Valid HTTPS market pilot origin required")
    else:
        if env.get("PAYPAL_ENVIRONMENT") != "sandbox":
            errors.append("PayPal sandbox required")
        path = Path(env.get("SCRAPRADAR_DB_PATH", ""))
        if not path.is_absolute() or not path.parent.is_dir() or not os.access(path.parent, os.W_OK):
            errors.append("Absolute writable sandbox database path required")
    return errors


if __name__ == "__main__":
    import sys
    problems = check(os.environ, sys.argv[1] if len(sys.argv) == 2 else "")
    print("\n".join(problems) if problems else "Local configuration checks passed; isolation and persistence still require verification.")
    sys.exit(bool(problems))
