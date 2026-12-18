"""Inspection-only bridge for restored Tests 165 and 169."""
import hashlib
import cv2
import numpy as np
from routes.recovered_test165_search import ReferenceSearch
from routes.recovered_test169_verifier import features, evaluate, decision

class ReferenceReview:
    def __init__(self, records):
        self.images = {}
        self.hashes = {}
        for record in records:
            if record.get("approved") is not True or record.get("authorized") is not True:
                continue
            raw = record["bytes"]
            digest = hashlib.sha256(raw).hexdigest()
            if digest != record.get("sha256"):
                raise ValueError("Reference integrity mismatch")
            image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE)
            if image is None:
                raise ValueError("Invalid reference image")
            key = record["id"]
            if key in self.images:
                raise ValueError("Duplicate reference ID")
            self.images[key] = ReferenceSearch.normalize(image)
            self.hashes[key] = digest
        self.searcher = ReferenceSearch(self.images)

    def inspect(self, image, source_sha256=None):
        query = ReferenceSearch.normalize(image)
        retrieval = self.searcher.search(query)
        candidates = []
        statuses = []
        fq = features(query)
        for key in retrieval["candidate_ids"]:
            ref = self.images[key]
            if self.hashes[key] == source_sha256 or np.array_equal(query, ref):
                continue
            try:
                evidence = evaluate(query, ref, fq, features(ref))
                status = "strong" if evidence["new"] else "related" if evidence["related"] else "clear"
                statuses.append(status)
                candidates.append({"reference_id": key, "status": status})
            except (cv2.error, ValueError, ArithmeticError):
                statuses.append("error")
        return {"status": decision(statuses, search_complete=False),
                "candidates": candidates, "fallback_used": retrieval["fallback_used"],
                "inspection_only": True, "search_complete": False,
                "grade_authority": False, "identity_authority": False,
                "approved_reference_count": len(self.images)}

