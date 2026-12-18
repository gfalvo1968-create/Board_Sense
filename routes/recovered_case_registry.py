"""Explicitly reviewed staging case registry; no automatic approval."""
import json
import re
from pathlib import Path

CASE_FILE = Path(__file__).resolve().parent.parent / "reference_data" / "recovered_case_NMC821_001.json"

def approved_case():
    case = json.loads(CASE_FILE.read_text(encoding="utf-8"))
    if (case.get("schema_version") != 1
        or case.get("scope") != "staging_inspection_only"
        or case.get("approved_for_staging_reference_review") is not True
        or case.get("identity_authority") is not False
        or case.get("grade_authority") is not False
        or case.get("physical_board_count") != 1):
        raise ValueError("Invalid staging reference approval")
    ids = tuple(v["sha256"] for v in case["views"])
    if len(ids) != 6 or len(set(ids)) != 6 or any(not re.fullmatch(r"[0-9a-f]{64}", x) for x in ids):
        raise ValueError("Invalid approved image list")
    return case, ids

def prepare_reference_review():
    from routes.recovered_library_loader import read_staging_bucket
    from routes.recovered_reference_review import ReferenceReview
    case, ids = approved_case()
    result = read_staging_bucket(approved_ids=ids)
    if result["approved_count"] != len(ids):
        raise ValueError("Incomplete staging reference case")
    review = ReferenceReview(result["records"])
    if len(review.images) != len(ids):
        raise ValueError("Incomplete reference search index")
    return case, result["verified_count"], review

