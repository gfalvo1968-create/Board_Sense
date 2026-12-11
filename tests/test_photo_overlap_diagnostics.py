"""Regression checks for diagnostic-only visual correspondence.

These tests explicitly forbid photo matching from establishing a physical
identity, even when two photos contain many geometrically aligned features.
"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from routes.photo_overlap_diagnostics import examine_photo_overlap


def patterned_board(seed):
    rng = np.random.default_rng(seed)
    image = np.full((700, 1000, 3), 230, dtype=np.uint8)
    cv2.rectangle(image, (80, 60), (910, 640), (28, 47, 55), -1)
    for i in range(230):
        x, y = int(rng.integers(95, 895)), int(rng.integers(75, 625))
        color = tuple(int(v) for v in rng.integers(90, 230, size=3))
        cv2.rectangle(image, (x, y),
                      (x + int(rng.integers(3, 17)), y + int(rng.integers(3, 16))),
                      color, -1)
        cv2.putText(image, str(i), (x, y), cv2.FONT_HERSHEY_SIMPLEX,
                    0.24, (230, 230, 230), 1)
    return image


class PhotoOverlapDiagnosticTests(unittest.TestCase):
    def test_identical_file_uploads_report_duplicate_not_independent_landmarks(self):
        with tempfile.TemporaryDirectory() as directory:
            a, b = Path(directory) / "first.png", Path(directory) / "second.png"
            image = patterned_board(41)
            cv2.imwrite(str(a), image)
            b.write_bytes(a.read_bytes())
            result = examine_photo_overlap([a, b])
        self.assertEqual(result["status"], "duplicate_uploads_detected")
        self.assertEqual(result["duplicate_photo_pairs"], [[1, 2]])
        self.assertEqual(result["pairs"][0]["status"], "duplicate_upload")
        self.assertTrue(result["pairs"][0]["exact_duplicate"])
        self.assertFalse(result["pairs"][0]["independent_physical_identity_verified"])
        self.assertNotIn("geometric_inliers", result["pairs"][0])
        self.assertNotIn("same_board", result)

    def test_overlapping_same_surface_can_produce_candidate_not_verification(self):
        image = patterned_board(41)
        homography = np.float32([[1.02, .03, 11], [-.03, 1.01, -5],
                                 [.00003, -.00002, 1]])
        shifted = cv2.warpPerspective(image, homography, (1000, 700),
                                      borderValue=(230, 230, 230))
        with tempfile.TemporaryDirectory() as directory:
            a, b = Path(directory) / "a.png", Path(directory) / "b.png"
            cv2.imwrite(str(a), image)
            cv2.imwrite(str(b), shifted)
            result = examine_photo_overlap([a, b])
        self.assertEqual(result["status"], "diagnostic_only")
        self.assertFalse(result["independent_physical_identity_verified"])
        self.assertEqual(result["pairs"][0]["status"], "overlapping_view_candidate")
        self.assertFalse(result["pairs"][0]["independent_physical_identity_verified"])
        self.assertNotIn("same_board", result)
        self.assertNotIn("grade", result)

    def test_different_patterned_boards_do_not_generate_overlap_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            a, b = Path(directory) / "a.png", Path(directory) / "b.png"
            cv2.imwrite(str(a), patterned_board(41))
            cv2.imwrite(str(b), patterned_board(88))
            result = examine_photo_overlap([a, b])
        self.assertEqual(result["status"], "diagnostic_only")
        self.assertEqual(result["pairs"][0]["status"], "inconclusive")
        self.assertFalse(result["pairs"][0]["independent_physical_identity_verified"])

    @unittest.skipUnless(hasattr(cv2, "SIFT_create"), "SIFT unavailable")
    def test_sift_fallback_is_inspection_only(self):
        from routes import photo_overlap_diagnostics as diagnostic
        image = patterned_board(41)
        shifted = cv2.warpAffine(image, cv2.getRotationMatrix2D((500,350), 8, .95), (1000,700))
        original = diagnostic._pair
        def force_fallback(a, b, sift=False):
            if not sift:
                return {"status": "inconclusive", "independent_physical_identity_verified": False}
            return original(a,b,sift=True)
        with tempfile.TemporaryDirectory() as directory:
            a, b = Path(directory) / "a.png", Path(directory) / "b.png"
            cv2.imwrite(str(a), image)
            cv2.imwrite(str(b), shifted)
            with patch.object(diagnostic, "_pair", side_effect=force_fallback):
                result = examine_photo_overlap([a,b])
        secondary = result["pairs"][0]["sift_registration"]
        self.assertEqual(secondary["status"], "overlapping_view_candidate")
        self.assertFalse(secondary["independent_physical_identity_verified"])
        self.assertFalse(result["independent_physical_identity_verified"])
        self.assertNotIn("grade", result)

    def test_glass_asymmetric_overlap_is_inspection_only(self):
        from routes.spike_glass_registration import compare
        rng = np.random.default_rng(42)
        points = np.float32([(x,y) for x in np.linspace(100,540,10) for y in np.linspace(100,540,10)])
        mapped = points - 50
        descriptors = rng.normal(size=(100,128)).astype(np.float32)
        a = ([cv2.KeyPoint(float(x),float(y),3) for x,y in points],
             descriptors, np.full((1000,1000),255,np.uint8))
        b = ([cv2.KeyPoint(float(x),float(y),3) for x,y in mapped],
             descriptors.copy(), np.full((600,600),255,np.uint8))
        result = compare(a,b)
        self.assertTrue(result.get("closeup_overlap_candidate"), result)
        self.assertEqual(result["status"], "inconclusive")
        self.assertFalse(result["independent_physical_identity_verified"])
        self.assertTrue(result["inspection_only"])
        # Missing features must be distinguished from a failed match.
        missing = compare(a,None)
        self.assertEqual(missing["feature_availability"], [True,False])
        self.assertNotIn("closeup_overlap_candidate", missing)
        # Unrelated geometry with identical descriptors is not enough.
        shuffled = mapped[rng.permutation(len(mapped))]
        c = ([cv2.KeyPoint(float(x),float(y),3) for x,y in shuffled],
             descriptors.copy(), b[2])
        self.assertNotIn("closeup_overlap_candidate", compare(a,c))

    def test_blank_photo_reports_inconclusive_without_proving_difference(self):
        with tempfile.TemporaryDirectory() as directory:
            a, b = Path(directory) / "a.png", Path(directory) / "b.png"
            cv2.imwrite(str(a), patterned_board(41))
            cv2.imwrite(str(b), np.full((700, 1000, 3), 235, dtype=np.uint8))
            result = examine_photo_overlap([a, b])
        self.assertEqual(result["pairs"][0]["status"], "insufficient_image_features")
        self.assertFalse(result["pairs"][0]["independent_physical_identity_verified"])


if __name__ == "__main__":
    unittest.main()
