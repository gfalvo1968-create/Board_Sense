"""Advisory reference consistency summary. Never grants merge authority."""

def summarize_reference_evidence(inspection, expected_views):
    base = {"identity_authority": False, "grade_authority": False,
            "identity_override": False}
    views = (inspection or {}).get("views", [])
    if (inspection or {}).get("status") != "inspection_complete" or len(views) != expected_views or expected_views not in range(2, 7):
        return {**base, "status": "REFERENCE_EVIDENCE_INCOMPLETE"}
    if [v.get("view_number") for v in views] != list(range(1, expected_views + 1)):
        return {**base, "status": "REFERENCE_EVIDENCE_INCOMPLETE"}
    related, unresolved = [], []
    for v in views:
        p = v.get("perspective") or {}
        qualified = any(
            isinstance(c, dict) and c.get("inliers", 0) >= 30
            and c.get("ratio", 0) >= .60 and c.get("coverage", 0) >= .05
            for c in p.get("candidates", [])
        )
        (related if p.get("status") == "PERSPECTIVE_EVIDENCE" and qualified else unresolved).append(v["view_number"])
    if not unresolved:
        status = "ALL_VIEWS_REFERENCE_RELATED"
        guidance = "All views support the approved reference layout. Physical identity still requires independent verification."
    elif not related:
        status = "NO_QUALIFYING_REFERENCE_EVIDENCE"
        guidance = "No qualifying reference evidence. The board may be unfamiliar; this is not a non-board finding."
    else:
        status = "PARTIAL_REFERENCE_SUPPORT"
        guidance = "Some views support the reference layout and others remain unresolved. Keep grading paused if identity is uncertain; review the unresolved views."
    return {**base, "status": status, "related_views": related,
            "unresolved_views": unresolved, "guidance": guidance}

