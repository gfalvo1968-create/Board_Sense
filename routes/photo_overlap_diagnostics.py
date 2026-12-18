"""Non-authoritative photo-overlap diagnostics for staging multi-photo PCB cases.

Matching visual features can support review but cannot prove that two images
depict the same physical item: two mass-produced boards may share a layout,
and opposite PCB faces may have no matching visual features. This module
NEVER authorizes combined grades, payout, or automatic case reconciliation.
"""
from itertools import combinations
from hashlib import sha256
import cv2
import numpy as np


def _features(path, sift=False):
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        return None
    h, w = image.shape[:2]
    if min(w, h) < 100:
        return None
    scale = min(1.0, 1050.0 / max(w, h))
    if scale < 1:
        image = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
    detector = (cv2.SIFT_create(nfeatures=1800) if sift else
                cv2.ORB_create(nfeatures=1400, scaleFactor=1.2, nlevels=8, fastThreshold=12))
    keypoints, descriptors = detector.detectAndCompute(image, None)
    if descriptors is None or len(keypoints) < 30:
        return None
    return keypoints, descriptors, (image.shape[1], image.shape[0])


def _pair(a, b, sift=False):
    if a is None or b is None:
        return {"status": "insufficient_image_features", "independent_physical_identity_verified": False}
    keypoints_a, desc_a, (wa, ha) = a
    keypoints_b, desc_b, (wb, hb) = b
    matcher = cv2.BFMatcher(cv2.NORM_L2 if sift else cv2.NORM_HAMMING)
    forward = matcher.knnMatch(desc_a, desc_b, k=2)
    reverse = matcher.knnMatch(desc_b, desc_a, k=2)

    def good(matches):
        return {m.queryIdx: m.trainIdx for pair in matches if len(pair) == 2
                for m, n in [pair] if m.distance < 0.70 * n.distance}

    f, r = good(forward), good(reverse)
    mutual = [(i, j) for i, j in f.items() if r.get(j) == i]
    if len(mutual) < 20:
        return {"status": "inconclusive", "mutual_matches": len(mutual),
                "independent_physical_identity_verified": False}
    pa = np.float32([keypoints_a[i].pt for i, j in mutual])
    pb = np.float32([keypoints_b[j].pt for i, j in mutual])
    hmat, inliers = cv2.findHomography(pa.reshape(-1, 1, 2), pb.reshape(-1, 1, 2),
                                       cv2.RANSAC, 3.0, maxIters=2000, confidence=0.995)
    if hmat is None or inliers is None:
        return {"status": "inconclusive", "mutual_matches": len(mutual),
                "independent_physical_identity_verified": False}
    mask = inliers.ravel().astype(bool)
    n = int(mask.sum())
    fraction = n / max(1, len(mutual))
    points = pa[mask]
    spread_x = float(np.ptp(points[:, 0])) / wa if n else 0
    spread_y = float(np.ptp(points[:, 1])) / ha if n else 0
    # Reject dense clusters of repeated pins/markings; require broad image
    # coverage and geometrically consistent feature correspondences.
    candidate = n >= 26 and fraction >= 0.68 and spread_x >= 0.18 and spread_y >= 0.16
    return {
        "status": "overlapping_view_candidate" if candidate else "inconclusive",
        "mutual_matches": len(mutual),
        "geometric_inliers": n,
        "inlier_fraction": round(fraction, 3),
        "inlier_spread": [round(spread_x, 3), round(spread_y, 3)],
        "independent_physical_identity_verified": False,
    }


def _file_digest(path):
    """Private exact-upload detector; no digest leaves this module."""
    digest = sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.digest()


def exact_duplicate_pairs(paths):
    """Bounded pre-claim check of validated upload bytes; return only view numbers."""
    digests = [_file_digest(path) for path in paths[:6]]
    return [[i + 1, j + 1] for i, j in combinations(range(len(digests)), 2)
            if digests[i] == digests[j]]


def _jpeg_duplicate_thumbnail(path):
    """Bounded, full-frame JPEG preview for staging duplicate review only."""
    from PIL import Image, ImageOps
    try:
        with Image.open(path) as image:
            if image.format != "JPEG" or image.width * image.height > 32_000_000:
                return None
            if min(image.size) < 128:
                return None
            # JPEG decoder downsampling avoids retaining full-size RGB copies.
            image.draft("RGB", (512, 512))
            preview = ImageOps.exif_transpose(image).convert("RGB")
            preview.thumbnail((512, 512), Image.Resampling.LANCZOS)
            pixels = np.asarray(preview, dtype=np.float32)
            if min(pixels.shape[:2]) < 96:
                return None
            # Flat images and minimal texture are not sufficient evidence.
            gray = pixels.mean(axis=2)
            if float(gray.std()) < 12 or float(np.abs(np.diff(gray, axis=1)).mean()) < 1:
                return None
            return pixels
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def near_identical_jpeg_pairs(paths):
    """Conservative full-frame similarity, not a physical identity decision.

    No cropping, feature registration, or perspective correction: different
    angles are legitimate evidence. At most six small JPEG thumbnails and 15
    comparisons. Thresholds are provisional and restricted to tester staging.
    """
    previews = [_jpeg_duplicate_thumbnail(path) for path in paths[:6]]
    pairs = []
    for i, j in combinations(range(len(previews)), 2):
        a, b = previews[i], previews[j]
        if a is None or b is None or a.shape != b.shape:
            continue
        delta = np.abs(a - b)
        if float(delta.mean()) > 2.5 or float(np.percentile(delta, 95)) > 9:
            continue
        # A localized change (e.g. a different component or marking) must
        # not be hidden by an otherwise almost identical full-board layout.
        tiles = [tile for row in np.array_split(delta, 8, axis=0)
                 for tile in np.array_split(row, 8, axis=1)]
        if max(float(tile.mean()) for tile in tiles) > 5:
            continue
        pairs.append([i + 1, j + 1])
    return pairs


def examine_photo_overlap(paths):
    """Return optional per-pair diagnostic evidence, never proof of identity.

    The input photographs are processed in memory and are not copied or
    retained by this module. No image contents, filenames, or hashes appear
    in the diagnostic response.
    """
    try:
        sampled_paths = paths[:6]
        digests = [_file_digest(path) for path in sampled_paths]
        # Avoid manufacturing hundreds of impressive "landmarks" from an
        # identical upload: identical file bytes are not independent evidence.
        visual_duplicates = {tuple(pair) for pair in near_identical_jpeg_pairs(sampled_paths)}
        features = [_features(path) for path in sampled_paths]
        pairs = []
        for i, j in combinations(range(len(features)), 2):
            if digests[i] == digests[j] or (i + 1, j + 1) in visual_duplicates:
                pairs.append({
                    "views": [i + 1, j + 1],
                    "status": "duplicate_upload",
                    "exact_duplicate": digests[i] == digests[j],
                    "visual_duplicate_candidate": (i + 1, j + 1) in visual_duplicates,
                    "independent_physical_identity_verified": False,
                })
            else:
                pairs.append({"views": [i + 1, j + 1], **_pair(features[i], features[j])})
        duplicates = [p["views"] for p in pairs if p["status"] == "duplicate_upload"]
        # Bounded secondary matching: cache at most six SIFT feature sets.
        # This is inspection only, never authorization to reconcile.
        if not duplicates and hasattr(cv2, 'SIFT_create'):
            pending = [p for p in pairs if p['status'] != 'overlapping_view_candidate']
            if pending:
                try:
                    indices = sorted({i for p in pending for i in p['views']})
                    secondary = {i: _features(sampled_paths[i-1], sift=True) for i in indices}
                    for p in pending:
                        i, j = p['views']
                        p['sift_registration'] = _pair(secondary[i], secondary[j], sift=True)
                except (cv2.error, ValueError, TypeError, AttributeError):
                    pass
        # Optional high-detail inspection; never interfere with duplicate detection
        # or the identity gate if the experimental detector cannot run.
        from routes.reference_inspection_gate import staging_enabled
        if not duplicates and staging_enabled():
            try:
                from routes.spike_glass_registration import features as glass_features, compare as glass_compare
                detail = [glass_features(path) for path in sampled_paths]
                for pair in pairs:
                    i, j = pair["views"]
                    pair["spike_glass_registration"] = glass_compare(detail[i-1], detail[j-1])
            except (cv2.error, ValueError, TypeError, AttributeError, ImportError):
                pass

        return {
            "status": "duplicate_uploads_detected" if duplicates else "diagnostic_only",
            "duplicate_photo_pairs": duplicates,
            "pairs": pairs,
            "independent_physical_identity_verified": False,
            "interpretation": (
                "Exact duplicate uploads are not independent evidence. Visual correspondences cannot prove physical identity: boards of the same model "
                "may match, and opposite faces may share no visual landmarks. Never merge grades or "
                "economics based on these metrics."
            ),
        }
    except (cv2.error, ValueError, TypeError):
        return {
            "status": "unavailable", "pairs": [],
            "independent_physical_identity_verified": False,
            "interpretation": "Diagnostic unavailable; no identity or grading inference permitted.",
        }

