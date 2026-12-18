"""Experimental affine evidence for staging inspection, never identity or grade authority."""
import cv2 as cv
import numpy as np

def normalize(image):
    if image.ndim != 2 or image.dtype != np.uint8 or min(image.shape) < 16:
        raise ValueError("Expected grayscale uint8 image")
    scale = min(1., 750 / max(image.shape))
    return cv.resize(image, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA) if scale < 1 else image

def transforms(image):
    yield 1., 0, image
    h,w=image.shape
    for tilt in (1.7, 2.5):
        for angle in (0,45,90,135):
            m=cv.getRotationMatrix2D((w/2,h/2),angle,1.)
            corners=np.array([[0,0],[w,0],[0,h],[w,h]],np.float32)
            xy=cv.transform(corners[None],m)[0]
            low=xy.min(axis=0); high=xy.max(axis=0)
            m[:,2]-=low
            rot=cv.warpAffine(image,m,tuple(np.ceil(high-low).astype(int)),borderMode=cv.BORDER_REPLICATE)
            blurred=cv.GaussianBlur(rot,(0,0),sigmaX=.8*tilt,sigmaY=.01)
            yield tilt,angle,cv.resize(blurred,None,fx=1/tilt,fy=1,interpolation=cv.INTER_AREA)

def qualifies(n,ratio,coverage):
    return n>=30 and ratio>=.60 and coverage>=.05

class PerspectiveReview:
    def __init__(self, images, hashes):
        if len(images)>6:
            raise ValueError("Experimental reference limit exceeded")
        self.hashes=dict(hashes)
        self.sift=cv.SIFT_create(nfeatures=1000)
        self.references={}
        for key,raw in images.items():
            a=normalize(raw)
            self.references[key]=(a,self.sift.detectAndCompute(a,None))
    def inspect(self,image,source_sha256=None):
        a=normalize(image)
        evidence=[]
        for tilt,angle,query in transforms(a):
            k,d=self.sift.detectAndCompute(query,None)
            if d is None: continue
            for key,(ref,(rk,rd)) in self.references.items():
                if self.hashes.get(key)==source_sha256 or np.array_equal(a,ref): continue
                if rd is None or len(rd)<2: continue
                pairs=cv.BFMatcher().knnMatch(d,rd,k=2)
                good=[p[0] for p in pairs if len(p)==2 and p[0].distance<.72*p[1].distance]
                if len(good)<4: continue
                p=np.float32([k[m.queryIdx].pt for m in good])
                q=np.float32([rk[m.trainIdx].pt for m in good])
                H,mask=cv.findHomography(p,q,cv.RANSAC,3.)
                if H is None or mask is None or not np.isfinite(H).all(): continue
                keep=mask.ravel().astype(bool)
                n=int(keep.sum())
                ratio=n/len(good)
                coverage=float(cv.contourArea(cv.convexHull(q[keep]))/ref.size) if n>=3 else 0.
                if qualifies(n,ratio,coverage):
                    evidence.append(dict(reference_id=key,inliers=n,ratio=ratio,coverage=coverage,tilt=tilt,angle=angle))
        evidence.sort(key=lambda x:(x["inliers"],x["ratio"],x["coverage"]),reverse=True)
        return {"status":"PERSPECTIVE_EVIDENCE" if evidence else "UNRESOLVED",
                "candidates":evidence[:6],"inspection_only":True,
                "identity_authority":False,"grade_authority":False,
                "search_complete":False}

