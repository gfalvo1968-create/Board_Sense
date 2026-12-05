"""Pure review-only policy for bounded photo corrections.

Not wired into any API or ledger. No retry authority is granted here.
A production transaction must atomically issue and consume one entitlement.
The caller must supply server-derived HMACs of validated upload bytes.
"""
from collections import Counter
from dataclasses import dataclass
import re

_DIGEST = re.compile(r"[0-9a-f]{64}")
MAX_REPLACEMENTS = 2
MIN_RETAINED = 2
ELIGIBLE_STATUS = "NON_BOARD_VIEW_REQUIRES_RETAKE"


@dataclass(frozen=True)
class CorrectionPlan:
    retained: tuple[str, ...]
    rejected: tuple[str, ...]
    view_count: int


def _valid_digests(values):
    return all(isinstance(v, str) and _DIGEST.fullmatch(v) for v in values)


def plan_correction(*, identity, view_digests, view_modes, already_retried=False):
    """Only an initial server-confirmed PCB screening hold qualifies.

    At least two screened views must be retained, and only one or two
    explicitly flagged views can be replaced. Other identity holds, mixed
    boards, malformed responses, and previous retries are not eligible.
    """
    if already_retried or not isinstance(identity, dict):
        return None
    if (identity.get("status") != ELIGIBLE_STATUS
            or identity.get("block_reconciliation") is not True):
        return None
    if not isinstance(view_digests, (list, tuple)) or not 3 <= len(view_digests) <= 6:
        return None
    if not _valid_digests(view_digests) or len(set(view_digests)) != len(view_digests):
        return None
    if not isinstance(view_modes, (list, tuple)) or len(view_modes) != len(view_digests):
        return None
    rows = identity.get("unsupported_views")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_REPLACEMENTS:
        return None
    positions = []
    for row in rows:
        if not isinstance(row, dict):
            return None
        index = row.get("view")
        # bool is a subclass of int; never accept it as a view index.
        if type(index) is not int or not 1 <= index <= len(view_digests):
            return None
        if row.get("mode") != "unknown" or view_modes[index - 1] != "unknown":
            return None
        positions.append(index)
    if len(set(positions)) != len(positions):
        return None
    if any(mode != "board" for i, mode in enumerate(view_modes, 1) if i not in positions):
        return None
    retained = tuple(d for i, d in enumerate(view_digests, 1) if i not in positions)
    if len(retained) < MIN_RETAINED:
        return None
    rejected = tuple(d for i, d in enumerate(view_digests, 1) if i in positions)
    return CorrectionPlan(retained, rejected, len(view_digests))


def matches_correction(plan, submitted):
    """Check exact retained evidence and bounded replacement, not board identity.

    Reordering views is acceptable. A replaced view must be new, all views
    must be distinct, and the total count must stay the same. The normal
    board/object/identity gates must still run. This function cannot spend,
    refund, or authorize a retry.
    """
    if not isinstance(plan, CorrectionPlan) or not isinstance(submitted, (list, tuple)):
        return False
    if len(submitted) != plan.view_count or not _valid_digests(submitted):
        return False
    if len(set(submitted)) != len(submitted):
        return False
    available = Counter(submitted)
    retained = Counter(plan.retained)
    if retained - available:
        return False
    if any(d in available for d in plan.rejected):
        return False
    return sum((available - retained).values()) == len(plan.rejected)
