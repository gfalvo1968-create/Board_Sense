"""Inspection-only fallback for low-contrast and nested package faces."""
import cv2
import numpy as np

def boundary_proposals(gray, mask):
    h,w=gray.shape
    area=cv2.countNonZero(mask)
    if area<100 or min(h,w)<100:return []
    lines=cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(gray)[0]
    if lines is None:return []
    vs,hs=[],[]
    short=min(h,w)
    for x1,y1,x2,y2 in np.asarray(lines).reshape(-1,4):
        dx,dy=abs(x2-x1),abs(y2-y1)
        if max(dx,dy)<max(28,short*.035) or min(dx,dy)/max(dx,dy)>.10:continue
        if dy>dx:vs.append((round((x1+x2)/2),round(min(y1,y2)),round(max(y1,y2))))
        else:hs.append((round((y1+y2)/2),round(min(x1,x2)),round(max(x1,x2))))
    def segments(raw):
        base=sorted(raw,key=lambda l:l[2]-l[1],reverse=True)[:65]
        merged=[]
        for x,a,b in base:
            for i,(xx,aa,bb) in enumerate(merged):
                if abs(x-xx)<=max(4,short*.009) and min(b,bb)+short*.09>=max(a,aa):
                    merged[i]=(xx,min(a,aa),max(b,bb));break
            else:merged.append((x,a,b))
        return list(dict.fromkeys(base+merged[:65]))
    vs,hs=segments(vs),segments(hs)
    result=[]
    seen=set()
    for x,a,b in vs:
        for xx,aa,bb in vs:
            bw=xx-x
            if not 45<=bw<=short*.45:continue
            y=min(a,aa);end=max(b,bb);bh=end-y
            if bh<40 or not .65<=bw/bh<=1.6 or max(0,min(b,bb)-max(a,aa))<.35*bh:continue
            if not .008<=bw*bh/area<=.30:continue
            def edge_near(t):
                opts=[(min(xx,q)-max(x,p),abs(z-t),z) for z,p,q in hs if abs(z-t)<=bw*.18 and min(xx,q)-max(x,p)>=bw*.30]
                return max(opts,key=lambda a:a[0]-.8*a[1])[2] if opts else None
            top,bot=edge_near(y),edge_near(end)
            # Require independent horizontal evidence at both ends.
            if top is None or bot is None:continue
            y,end=top,bot
            bh=end-y
            if bh<40 or not .65<=bw/bh<=1.6 or not .008<=bw*bh/area<=.30:continue
            box=(x,y,bw,bh)
            if box in seen:continue
            seen.add(box)
            pad=max(5,round(min(bw,bh)*.15))
            if x-pad<0 or y-pad<0 or xx+pad>w or end+pad>h:continue
            sides=[mask[y-pad:y,x:xx],mask[end:end+pad,x:xx],mask[y:end,x-pad:x],mask[y:end,xx:xx+pad]]
            sup=[float(np.mean(s>0)) for s in sides]
            if sum(s>=.6 for s in sup)<2 or np.mean(sup)<.52:continue
            p=max(3,min(bw,bh)//8)
            face=gray[y+p:end-p,x+p:xx-p]
            if not face.size:continue
            med=float(np.median(face))
            coh=float(np.mean(np.abs(face.astype(np.float32)-med)<=22))
            ed=float(np.mean(cv2.Canny(cv2.GaussianBlur(face,(5,5),0),35,90)>0))
            if med>125 or coh<.68 or ed>.10:continue
            contrasts=[abs(float(np.median(q))-med) for q in [gray[y-pad:y,x+p:xx-p],gray[end:end+pad,x+p:xx-p],gray[y+p:end-p,x-pad:x],gray[y+p:end-p,xx:xx+pad]]]
            if sum(t>=9 for t in contrasts)<2:continue
            score=2+.5*sum(s>=.6 for s in sup)+coh-ed-abs(float(np.log(bw/bh)))
            result.append((score,box))
    selected=[]
    for score,box in sorted(result,reverse=True):
        x,y,bw,bh=box
        def overlaps(q):
            xx,yy,ww,hh=q
            intersection=max(0,min(x+bw,xx+ww)-max(x,xx))*max(0,min(y+bh,yy+hh)-max(y,yy))
            return intersection/max(1,min(bw*bh,ww*hh))>.65
        if any(overlaps(q) for q in selected):continue
        selected.append(box)
        if len(selected)>=4:break
    return selected
