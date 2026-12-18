"""Combine independent evidence paths for private staging inspection only."""
from routes.recovered_case_registry import prepare_reference_review
from routes.recovered_perspective_review import PerspectiveReview

class DualReferenceReview:
    def __init__(self, original):
        self.original = original
        self.perspective = PerspectiveReview(original.images, original.hashes)

    def inspect(self, image, source_sha256):
        original = self.original.inspect(image, source_sha256)
        perspective = self.perspective.inspect(image, source_sha256)
        return {
            "original": original,
            "perspective": perspective,
            "inspection_only": True,
            "identity_authority": False,
            "grade_authority": False,
            "search_complete": False,
            "reference_evidence_present": (
                original["status"] in ("REVIEW_STRONG", "REVIEW_RELATED")
                or perspective["status"] == "PERSPECTIVE_EVIDENCE"
            ),
        }

def prepare_dual_review():
    case, verified_count, original = prepare_reference_review()
    return case, verified_count, DualReferenceReview(original)

