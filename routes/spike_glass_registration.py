"""Inspection-only high-detail registration adapted from Test 129.
Never establishes unique physical identity, merges evidence or changes grades.
"""
import cv2
import numpy as np
from routes.board_region import board_region_mask

def features(path):
    image = cv2.imread(str(path))
    if image is None or min(image.shape[:2]) < 100:
        return None
    h,w = image.shape[:2]
    scale = min(1.,1600./max(h,w))
    image = cv2.resize(image,(round(w*scale),round(h*scale)),interpolation=cv2.INTER_AREA)
    mask = board_region_mask(image)
    if not np.any(mask):
        return None
    mask = cv2.erode(mask,np.ones((7,7),np.uint8))
    gray = cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
    k,d = cv2.SIFT_create(nfeatures=3000,contrastThreshold=.012).detectAndCompute(gray,mask)
    return (k,d,mask) if d is not None and len(k)>=24 else None

def compare(a,b):
    result = {"status":"inconclusive","inspection_only":True,"independent_physical_identity_verified":False}
    if a is None or b is None:
        result["reason"] = "missing_or_insufficient_masked_features"
        result["feature_availability"] = [a is not None, b is not None]
        return result
    ka,da,ma = a
    kb,db,mb = b
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    def good(x,y):
        return {m.queryIdx:m.trainIdx for pair in matcher.knnMatch(x,y,k=2) if len(pair)==2 for m,n in [pair] if m.distance<.75*n.distance}
    f,r = good(da,db),good(db,da)
    pairs = [(i,j) for i,j in f.items() if r.get(j)==i]
    result["mutual_matches"] = len(pairs)
    if len(pairs)<24:
        result["reason"] = "insufficient_mutual_matches"
        return result
    pa = np.float32([ka[i].pt for i,j in pairs])
    pb = np.float32([kb[j].pt for i,j in pairs])
    H,flags = cv2.findHomography(pa,pb,cv2.RANSAC,4.,maxIters=2000,confidence=.995)
    if H is None or flags is None or not np.isfinite(H).all():
        return result
    keep = flags.ravel().astype(bool)
    n = int(keep.sum())
    result.update(inliers=n,inlier_fraction=round(n/len(pairs),3))
    if n<24:
        return result
    coverage = [cv2.contourArea(cv2.convexHull(p[keep]))/max(1,cv2.countNonZero(m)) for p,m in ((pa,ma),(pb,mb))]
    result["coverage"] = [round(x,3) for x in coverage]
    # Asymmetric coverage can indicate a crop of a larger view.
    # Keep this separate from full overlap and never grant identity authority.
    if n>=80 and n/len(pairs)>=.85 and min(coverage)>=.12 and max(coverage)>=.45 and min(coverage)<.25:
        result["closeup_overlap_candidate"] = True
        result["closeup_inspection_targets"] = select_inspection_targets(pa[keep],pb[keep],ma,mb)
    result["reason"] = "coverage_or_inlier_fraction_below_full_overlap_threshold"
    if n/len(pairs)>=.68 and min(coverage)>=.25:
        result["status"] = "same_face_overlap_candidate"
        result["reason"] = "full_overlap_criteria_met"
        result["inspection_targets"] = select_inspection_targets(pa[keep],pb[keep],ma,mb)
    return result

def select_inspection_targets(pa,pb,ma,mb):
    """Suggest paired crop regions around spatially separated registered points.

    These are inspection hints, not detected mounting holes or components.
    Boxes are normalized to the respective analysis image, never a grade signal.
    """
    targets=[]
    if len(pa)!=len(pb) or len(pa)<24:
        return targets
    ha,wa=ma.shape
    hb,wb=mb.shape
    selected=[]
    def box(point,mask):
        h,w=mask.shape
        if not np.isfinite(point).all():
            return None
        x,y=map(float,point)
        radius=max(12,round(min(w,h)*.045))
        x0,y0=int(round(x))-radius,int(round(y))-radius
        x1,y1=x0+2*radius,y0+2*radius
        if x0<0 or y0<0 or x1>w or y1>h:
            return None
        if cv2.countNonZero(mask[y0:y1,x0:x1])<.85*(x1-x0)*(y1-y0):
            return None
        return [round(x0/w,6),round(y0/h,6),round(x1/w,6),round(y1/h,6)]
    candidates=[]
    for a,b in zip(pa,pb):
        aa,bb=box(a,ma),box(b,mb)
        if aa is not None and bb is not None:
            candidates.append((np.asarray(a)/[wa,ha],np.asarray(b)/[wb,hb],aa,bb))
    while candidates and len(targets)<4:
        def separation(item):
            if not selected:
                return -float(np.linalg.norm(item[0]-.5))
            return min(min(np.linalg.norm(item[0]-a),np.linalg.norm(item[1]-b)) for a,b in selected)
        i=max(range(len(candidates)),key=lambda i:separation(candidates[i]))
        item=candidates.pop(i)
        if selected and separation(item)<.12:
            break
        a,b,aa,bb=item
        selected.append((a,b))
        targets.append({"view_a_box":aa,"view_b_box":bb,
                        "label":"registered visual landmark",
                        "inspection_only":True})
    return targets
