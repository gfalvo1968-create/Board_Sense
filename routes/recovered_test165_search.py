"""Test 165 dual-path candidate retrieval, adapted from original check.py.
Candidate retrieval only: never proves identity, material, grade or price.
Pass only reviewed, authorized reference images. Grayscale uint8 inputs.
"""
import cv2 as cv
import numpy as np

class ReferenceSearch:
    def __init__(self, references):
        self.ids = tuple(references)
        rng = np.random.default_rng(160)
        self.bits = np.stack([rng.choice(256,16,replace=False) for _ in range(3)])
        real = [self.keys(self.desc(self.normalize(references[k]),100)) for k in self.ids]
        self.indexes = []
        for j in range(3):
            chunks = [(x[:,j].astype(np.uint64)<<32)|i for i,x in enumerate(real)]
            packed = np.concatenate(chunks) if chunks else np.empty(0,np.uint64)
            packed.sort()
            offsets = np.searchsorted(packed,np.arange(65537,dtype=np.uint64)<<32)
            self.indexes.append((offsets,packed.astype(np.uint32)))

    @staticmethod
    def normalize(a):
        if not isinstance(a,np.ndarray) or a.ndim!=2 or a.dtype!=np.uint8 or min(a.shape)<16:
            raise ValueError("Expected grayscale uint8 image")
        s=min(1.,900/max(a.shape))
        return cv.resize(a,None,fx=s,fy=s,interpolation=cv.INTER_AREA) if s<1 else a

    @staticmethod
    def desc(a,n=400,fallback=False):
        orb=cv.ORB_create(nfeatures=n,edgeThreshold=15,fastThreshold=10) if fallback else cv.ORB_create(nfeatures=n)
        _,d=orb.detectAndCompute(a,None)
        return d if d is not None else np.empty((0,32),np.uint8)

    def keys(self,d):
        b=np.unpackbits(d,axis=1)
        return (b[:,self.bits]*(1<<np.arange(16))).sum(axis=2).astype(np.uint16)

    def votes(self,d):
        k=self.keys(d)
        votes=np.zeros(len(self.ids),np.int32)
        for j,(offsets,ids) in enumerate(self.indexes):
            for h in np.unique(k[:,j]):
                np.add.at(votes,np.unique(ids[offsets[int(h)]:offsets[int(h)+1]]),1)
        return votes

    def search(self,image):
        a=self.normalize(image)
        votes=self.votes(self.desc(a))
        def ranked(v):
            return [int(i) for i in np.argsort(-v,kind="stable")[:10] if v[i]>0]
        primary=ranked(votes)
        triggered=bool(len(votes) and int(votes.max())<35)
        if triggered:
            for scale in (1.5,2.,3.):
                enlarged=cv.resize(a,None,fx=scale,fy=scale,interpolation=cv.INTER_CUBIC)
                votes=np.maximum(votes,self.votes(self.desc(enlarged,fallback=True)))
        union=list(primary)
        if triggered:
            union.extend(i for i in ranked(votes) if i not in union)
        return {"candidate_ids":[self.ids[i] for i in union],
                "primary_ids":[self.ids[i] for i in primary],
                "fallback_used":triggered,"review_only":True,
                "search_complete":False}

