"""Recovered Test 169 optimized photographic evidence verifier.

Algorithm restored from shared168.py and test153.py in the original
Test 169 archive. This compares photographic evidence, not independent
component identities, grades, or material quantities. Review only.
"""
import cv2 as cv
import numpy as np


def dh(a):
    a = cv.resize(a, (9, 8))
    return a[:, :-1] > a[:, 1:]


def features(a):
    return cv.SIFT_create(nfeatures=2200).detectAndCompute(a, None)


def shared(a, b, fa, fb):
    ka, da = fa
    kb, db = fb
    n = 0
    ratio = coverage = over = corr = 0
    sn = 0
    rot = min(int(np.count_nonzero(dh(a) != dh(np.rot90(b, k)))) for k in range(4)) <= 5
    if da is not None and db is not None and len(db) > 1:
        m = [x for pair in cv.BFMatcher().knnMatch(da, db, k=2)
             if len(pair) == 2 for x, y in [pair] if x.distance < .72 * y.distance]
        if len(m) >= 4:
            p = np.float32([ka[x.queryIdx].pt for x in m])
            q = np.float32([kb[x.trainIdx].pt for x in m])
            H, mask = cv.findHomography(p, q, cv.RANSAC, 3)
            if H is not None and mask is not None:
                keep = mask.ravel().astype(bool)
                n = int(keep.sum())
                ratio = n / len(m)
                if n >= 3:
                    coverage = cv.contourArea(cv.convexHull(q[keep])) / (b.shape[0] * b.shape[1])
                if len(m) >= 20:
                    sn = n
                    w = cv.warpPerspective(a, H, (b.shape[1], b.shape[0]))
                    valid = cv.warpPerspective(np.ones_like(a) * 255, H, (b.shape[1], b.shape[0])) > 254
                    valid = cv.erode(valid.astype('uint8'), np.ones((7, 7), np.uint8)).astype(bool)
                    if valid.sum() >= 1000:
                        def grad(x):
                            return cv.Laplacian(cv.GaussianBlur(x, (5, 5), 0), cv.CV_32F)
                        x, y = grad(w)[valid], grad(b)[valid]
                        den = np.linalg.norm(x) * np.linalg.norm(y)
                        corr = float(np.dot(x, y) / den) if den else 0
                        over = float(valid.mean())
    return dict(combined=rot or (n >= 20 and ratio >= .6 and coverage >= .05)), sn, over, corr


def evaluate(a, b, fa, fb):
    old, n, over, c = shared(a, b, fa, fb)
    base = n >= 20 and over >= .20 and c >= .85
    best = -1
    for k in range(4):
        r = np.rot90(b, k).copy()
        if r.shape == a.shape:
            x = cv.Laplacian(cv.GaussianBlur(a, (5, 5), 0), cv.CV_32F).ravel()
            y = cv.Laplacian(cv.GaussianBlur(r, (5, 5), 0), cv.CV_32F).ravel()
            den = np.linalg.norm(x) * np.linalg.norm(y)
            v = float(np.dot(x, y) / den) if den else 0
            if k:
                base = base or v >= .95
            u = cv.GaussianBlur(a, (9, 9), 0).astype('float32').ravel()
            z = cv.GaussianBlur(r, (9, 9), 0).astype('float32').ravel()
            u -= u.mean()
            z -= z.mean()
            d = np.linalg.norm(u) * np.linalg.norm(z)
            p = float(np.dot(u, z) / d) if d else 0
            if p >= .995:
                best = max(best, v)
    new = base or best >= .80 or (n >= 40 and over >= .80 and c >= .78)
    return dict(baseline=base, new=new, related=old['combined'],
                inliers=n, overlap=over, gradient=c, aligned_gradient=best)


def decision(results, *, search_complete=False):
    # Original Test 169 evidence gate. Completeness is server-owned.
    allowed = {'strong', 'related', 'clear', 'unavailable', 'error'}
    if any(x not in allowed for x in results):
        raise ValueError('unknown verification status')
    if 'strong' in results:
        return 'REVIEW_STRONG'
    if 'related' in results:
        return 'REVIEW_RELATED'
    if not search_complete or any(x in ('unavailable', 'error') for x in results):
        return 'PENDING_VERIFICATION'
    return 'ELIGIBLE_FOR_REVIEW'

