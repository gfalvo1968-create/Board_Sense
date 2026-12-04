"""Test 098 recovery: bounded, inspection-only refinement of rejected package regions."""
import cv2
import numpy as np
from routes.board_region import board_region_mask

def iou(a,b):
    x,y,w,h=a; X,Y,W,H=b
    z=max(0,min(x+w,X+W)-max(x,X))*max(0,min(y+h,Y+H)-max(y,Y))
    return z/max(1,w*h+W*H-z)

def refine(image, proposals, mask, limit=80):
    if image is None or image.ndim!=3 or image.shape[2]!=3:
        return []
    height,width=image.shape[:2]
    if not height or not width or mask is None or mask.shape!=(height,width) or not cv2.countNonZero(mask):
        return []
    scale=width/1000
    gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
    sat=cv2.cvtColor(image,cv2.COLOR_BGR2HSV)[:,:,1]
    out=[]
    for x,y,w,h in proposals[:min(80,max(0,int(limit)))]:
        if not (18<=w/scale<=85 and 18<=h/scale<=85):continue
        pad=round(6*scale)
        X,Y=max(0,x-pad),max(0,y-pad)
        X2,Y2=min(width,x+w+pad),min(height,y+h+pad)
        if X2<=X or Y2<=Y:continue
        q=gray[Y:Y2,X:X2]; s=sat[Y:Y2,X:X2]
        for p in (35,50):
            m=((q<=np.percentile(q,p))&(s<105)).astype('uint8')*255
            m=cv2.morphologyEx(m,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
            cs,_=cv2.findContours(m,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
            for c in cs:
                u,t,W,H=cv2.boundingRect(c)
                if min(W,H)<12*scale or max(W,H)>75*scale or not .55<=W/H<=1.8 or cv2.contourArea(c)/(W*H)<.55:continue
                for dx,dy in ((0,round(H*.2)),(round(W*.2),0)):
                    bx,by=max(0,X+u-dx),max(0,Y+t-dy)
                    ex,ey=min(width,X+u+W+dx),min(height,Y+t+H+dy)
                    b=[bx,by,ex-bx,ey-by]
                    if b[2]<=0 or b[3]<=0 or np.mean(mask[by:ey,bx:ex]>0)<.8:continue
                    if any(iou(b,r)>.85 for r in out):continue
                    out.append(b)
                    if len(out)>=80:return out
    return out

def inspect_refinement(path, components):
    """Use existing rejected proposals; emit original photo coordinates only."""
    packet={"status":"unavailable","inspection_only":True,"candidates":[],
            "note":"Candidate locations only; not verified components, identity, grade or material evidence."}
    image=cv2.imread(path)
    if image is None:return packet
    oh,ow=image.shape[:2]
    if max(oh,ow)>1400:
        factor=1400/max(oh,ow)
        image=cv2.resize(image,(max(1,int(ow*factor)),max(1,int(oh*factor))),interpolation=cv2.INTER_AREA)
    h,w=image.shape[:2]; sx=w/ow;sy=h/oh
    mask=board_region_mask(image)
    if not cv2.countNonZero(mask):
        packet["status"]="board_support_unavailable";return packet
    rejected=(components.get("diagnostics") or {}).get("rejected_package_regions") or []
    proposals=[[round(r["x"]*sx),round(r["y"]*sy),max(1,round(r["w"]*sx)),max(1,round(r["h"]*sy))] for r in rejected[:80]]
    boxes=refine(image,proposals,mask)
    packet["status"]="inspection_candidates" if boxes else "no_candidates"
    packet["candidates"]=[{"box":[max(0,round(x/sx)),max(0,round(y/sy)),min(ow,round((x+bw)/sx))-max(0,round(x/sx)),min(oh,round((y+bh)/sy))-max(0,round(y/sy))],"confirmed":False,"source":"test098_local_refinement"} for x,y,bw,bh in boxes]
    return packet
