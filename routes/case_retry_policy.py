"""Pure retry policy; persistence and atomic consumption are required separately."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from hmac import compare_digest

RETRY_WINDOW = timedelta(minutes=15)

@dataclass(frozen=True)
class PendingCase:
    visitor: str
    fingerprint: str
    created_at: datetime
    state: str = "awaiting_confirmation"

def confirmation_allowed(case: PendingCase, visitor: str, fingerprint: str,
                         now: datetime, confirmed: bool) -> bool:
    if not confirmed or case.state != "awaiting_confirmation":
        return False
    if case.created_at.tzinfo is None or now.tzinfo is None:
        return False
    if not timedelta(0) <= now - case.created_at < RETRY_WINDOW:
        return False
    return (compare_digest(case.visitor, visitor) and
            compare_digest(case.fingerprint, fingerprint))
