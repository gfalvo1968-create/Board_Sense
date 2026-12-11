"""Conservative face geometry leads for inspection only, not IC counts or grading."""
import cv2
import numpy as np
from routes.board_region import region_on_board
from routes.package_boundary_inspection import boundary_proposals

LABEL = "Large package face / inspection candidate"

def large_package_leads(image, mask):
    h, w = image.shape[:2]
    if mask.shape != (h,w) or not cv2.countNonZero(mask):
        return []
    scale = min(1.0, 1200/max(h,w))
    work = cv2.resize(image,(max(1,round(w*scale)),max(1,round(h*scale)))) if scale<1 else image
    sh,sw=work.shape[:2]
    m=cv2.resize(mask,(sw,sh),interpolation=cv2.INTER_NEAREST)
    gray=cv2.cvtColor(work,cv2.COLOR_BGR2GRAY)
    hsv=cv2.cvtColor(work,cv2.COLOR_BGR2HSV)
    area=cv2.countNonZero(m)
    if area<100:return []
    # Low-chroma dark faces and enclosed boundaries offer independent leads.
    # Do not require external pins: BGA and other hidden interconnects exist.
    dark=cv2.inRange(hsv,np.array([0,0,0]),np.array([179,105,125]))
    dark=cv2.bitwise_and(dark,m)
    edge=cv2.Canny(cv2.GaussianBlur(gray,(3,3),0),20,65)
    masks=[cv2.morphologyEx(dark,cv2.MORPH_CLOSE,np.ones((5,5),np.uint8)),
           cv2.morphologyEx(edge,cv2.MORPH_CLOSE,np.ones((7,7),np.uint8))]
    candidates=[]
    for binary in masks:
        contours,_=cv2.findContours(binary,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
        for c in sorted(contours,key=cv2.contourArea,reverse=True)[:180]:
            a=cv2.contourArea(c);x,y,bw,bh=cv2.boundingRect(c)
            if not (.008<=a/area<=.30 and a/max(1,bw*bh)>=.84 and min(bw,bh)>=32 and max(bw,bh)/min(bw,bh)<=1.85):continue
            if x<3 or y<3 or x+bw>sw-3 or y+bh>sh-3:continue
            box=dict(x=x,y=y,w=bw,h=bh)
            if not region_on_board(m,box,minimum_coverage=.90):continue
            px,py=max(1,bw//8),max(1,bh//8)
            face=gray[y+py:y+bh-py,x+px:x+bw-px]
            color=hsv[y+py:y+bh-py,x+px:x+bw-px]
            if not face.size:continue
            median=float(np.median(face))
            if median>125 or np.mean(np.abs(face.astype(np.float32)-median)<=22)<.70:continue
            if np.mean((color[:,:,0]>=14)&(color[:,:,0]<=105)&(color[:,:,1]>=70))>.30:continue
            if np.mean(cv2.Canny(face,30,80)>0)>.12:continue
            # Require a boundary that separates the face from its surroundings.
            # Rounded and printed shapes can still imitate packages: candidate only.
            rim=[]
            for inside,outside in [(gray[y+py,x+px:x+bw-px],gray[y-2,x+px:x+bw-px]),(gray[y+bh-py-1,x+px:x+bw-px],gray[y+bh+1,x+px:x+bw-px]),(gray[y+py:y+bh-py,x+px],gray[y+py:y+bh-py,x-2]),(gray[y+py:y+bh-py,x+bw-px-1],gray[y+py:y+bh-py,x+bw+1])]:
                rim.append(abs(float(np.median(inside))-float(np.median(outside))))
            if sum(d>=12 for d in rim)<3:continue
            x0=round(x*w/sw);y0=round(y*h/sh)
            x1=min(w,round((x+bw)*w/sw));y1=min(h,round((y+bh)*h/sh))
            candidates.append(dict(type=LABEL,x=x0,y=y0,w=x1-x0,h=y1-y0,
                confidence=None,inspection_only=True,geometry_guard="Enclosed large face candidate; hidden connections are possible. Verify package and markings. Not an IC count, grade, or metal claim."))
    def overlap(a,b):
        i=max(0,min(a['x']+a['w'],b['x']+b['w'])-max(a['x'],b['x']))*max(0,min(a['y']+a['h'],b['y']+b['h'])-max(a['y'],b['y']))
        return i/max(1,min(a['w']*a['h'],b['w']*b['h']))
    # Boundary-based leads may bridge a local hole in the inspection mask.
    # Never modify that mask, the scored component regions, or the frame gate.
    boundary=[]
    for x,y,bw,bh in boundary_proposals(gray,m):
        x0,y0=round(x*w/sw),round(y*h/sh)
        x1,y1=min(w,round((x+bw)*w/sw)),min(h,round((y+bh)*h/sh))
        boundary.append(dict(type=LABEL,x=x0,y=y0,w=x1-x0,h=y1-y0,
            confidence=None,inspection_only=True,geometry_guard="Opposing package-like boundaries and surrounding PCB support; inspect face and markings. Not a verified IC, grade or metal claim."))
    selected=[]
    for r in boundary+sorted(candidates,key=lambda q:q['w']*q['h'],reverse=True):
        if any(overlap(r,k)>.65 for k in selected):continue
        selected.append(r)
        if len(selected)>=4:break
    return selected
