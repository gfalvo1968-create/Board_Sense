"""Conservative first-stage object gate for Board Sense.

SPIKE Object Gate v0.6 answers whether an upload is a PCB, loose component,
speaker/audio driver, or unknown. PCB construction is judged from structure
first, not solder-mask color, so tan/brown, blue, red and black boards can pass
alongside green boards.
"""

import math
import cv2
import numpy as np
from routes.component_discriminator import discriminate_components


def _largest_foreground(gray):
    h, w = gray.shape[:2]
    border = np.concatenate([
        gray[:max(2,h//20),:].ravel(), gray[-max(2,h//20):,:].ravel(),
        gray[:,:max(2,w//20)].ravel(), gray[:,-max(2,w//20):].ravel()
    ])
    bg = float(np.median(border))
    diff = cv2.absdiff(gray, np.full_like(gray, int(bg)))
    _, mask = cv2.threshold(diff, 22, 255, cv2.THRESH_BINARY)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9,9),np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3,3),np.uint8))
    contours,_ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None,0.0
    c=max(contours,key=cv2.contourArea)
    return c,float(cv2.contourArea(c)/max(h*w,1))


def _pcb_color_ratio(hsv):
    """Broad solder-mask/substrate support only. Never used as sole proof."""
    masks = [
        cv2.inRange(hsv,np.array([28,35,20]),np.array([105,255,255])),  # green
        cv2.inRange(hsv,np.array([90,35,20]),np.array([135,255,255])),  # blue
        cv2.inRange(hsv,np.array([0,35,20]),np.array([12,255,255])),    # red/brown low hue
        cv2.inRange(hsv,np.array([8,25,20]),np.array([30,220,230])),    # tan/brown
    ]
    dark = cv2.inRange(hsv,np.array([0,0,0]),np.array([179,255,72]))    # black mask/substrate
    combined = dark.copy()
    for m in masks:
        combined = cv2.bitwise_or(combined,m)
    return float(cv2.countNonZero(combined)/max(combined.size,1))


def _localized_solder_pads(hsv, mask):
    """Distributed neutral highlights support PCB routing, never recovery points."""
    gray = cv2.cvtColor(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), cv2.COLOR_BGR2GRAY)
    highlights = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT,
                    cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11,11)))
    binary = np.uint8((highlights >= 25) & (gray >= 90) &
                     (hsv[:,:,1] <= 110) & (mask > 0)) * 255
    contours,_ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    centers = []
    for contour in contours:
        area = cv2.contourArea(contour)
        x,y,w,h = cv2.boundingRect(contour)
        perimeter = cv2.arcLength(contour, True)
        if (2 <= area <= mask.size*.0003 and .5 <= w/max(h,1) <= 2 and
                perimeter and 4*math.pi*area/(perimeter*perimeter) >= .5):
            centers.append((x+w/2, y+h/2))
    span = [0.0, 0.0]
    if len(centers) >= 2:
        _,_,width,height = cv2.boundingRect(mask)
        span = (np.ptp(np.array(centers),axis=0) /
                np.array([max(width,1),max(height,1)])).tolist()
    return {"supported":bool(len(centers) >= 40 and min(span) >= .35),
            "highlight_count":len(centers), "span_fraction":[round(x,3) for x in span]}


def _localized_pcb_evidence(hsv, edges, components, scale_x=1.0, scale_y=1.0):
    """Check circuit detail inside an isolated surface, not the whole photo.

    Color only locates a candidate. Supported packages, solder patterns or
    repeated contact pads must also be present before this can rescue routing.
    No recovery points or metal quantities come from this measurement.
    """
    surface = cv2.inRange(hsv, np.array([28,45,20]), np.array([135,255,255]))
    k = max(3, (min(surface.shape)//100) | 1)
    surface = cv2.morphologyEx(surface, cv2.MORPH_CLOSE,
                              np.ones((k,k),np.uint8), iterations=2)
    contours,_ = cv2.findContours(surface, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = {"supported":False,"surface_ratio":0.0,"circuit_edge_ratio":0.0}
    other_construction = (int(components.get("solder_side_likelihood",0)) >= 55 or
                    int(components.get("solder_joint_like",0)) >= 10 or
                    (int(components.get("contact_pad_like",0)) >= 4 and
                     float(components.get("contact_pattern_score",0)) >= .60))
    for contour in contours:
        ratio = cv2.contourArea(contour)/max(1,surface.size)
        rw,rh = cv2.minAreaRect(contour)[1]
        if not (.08 <= ratio <= .95 and cv2.contourArea(contour)/max(1,rw*rh) >= .50):
            continue
        mask = np.zeros_like(surface)
        cv2.drawContours(mask,[contour],-1,255,-1)
        mask = cv2.erode(mask,np.ones((5,5),np.uint8))
        detail = cv2.countNonZero(cv2.bitwise_and(edges,mask))/max(1,cv2.countNonZero(mask))
        local_packages = 0
        for region in components.get("regions",[]):
            if region.get("type") != "IC-like package":
                continue
            x,y = int(region["x"]*scale_x),int(region["y"]*scale_y)
            rw,rh = max(1,int(region["w"]*scale_x)),max(1,int(region["h"]*scale_y))
            roi = mask[y:y+rh,x:x+rw]
            if roi.size == rw*rh and cv2.countNonZero(roi)/roi.size >= .65:
                local_packages += 1
        pads = _localized_solder_pads(hsv, mask)
        supported = (pads["supported"] and detail >= .025 or
                     (local_packages >= 1 or other_construction) and detail >= .055 or
                     local_packages >= 2 and detail >= .025)
        if supported or ratio > best["surface_ratio"]:
            best = {"supported":bool(supported),"surface_ratio":round(ratio,4),
                    "circuit_edge_ratio":round(detail,4),"supported_local_packages":local_packages, "solder_pad_pattern":pads}
        if supported:
            break
    return best


def _dark_board_local_edge_ratio(gray, edges):
    """Candidate circuit texture inside a dark object on a light background.

    This is only supporting evidence. A dark sheet or piece of fabric must
    never qualify without independent electronic construction signals.
    """
    h, w = gray.shape[:2]
    border = np.concatenate((gray[:max(2, h//20), :].ravel(),
                             gray[-max(2, h//20):, :].ravel(),
                             gray[:, :max(2, w//20)].ravel(),
                             gray[:, -max(2, w//20):].ravel()))
    background = float(np.median(border))
    if background < 155:
        return {"supported": False, "edge_ratio": 0.0, "surface_ratio": 0.0}
    threshold = int(min(125, background - 45))
    mask = np.uint8(gray < threshold) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((11, 11), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return {"supported": False, "edge_ratio": 0.0, "surface_ratio": 0.0}
    contour = max(contours, key=cv2.contourArea)
    surface_ratio = cv2.contourArea(contour) / max(1, h*w)
    if not .10 <= surface_ratio <= .80:
        return {"supported": False, "edge_ratio": 0.0, "surface_ratio": round(surface_ratio, 4)}
    isolated = np.zeros_like(gray)
    cv2.drawContours(isolated, [contour], -1, 255, -1)
    local_edge_ratio = cv2.countNonZero(cv2.bitwise_and(edges, isolated)) / max(1, cv2.countNonZero(isolated))
    return {"supported": bool(local_edge_ratio >= .045),
            "edge_ratio": round(local_edge_ratio, 4),
            "surface_ratio": round(surface_ratio, 4)}


def _speaker_signature(gray, board_score, foreground_ratio):
    """Conservative loudspeaker geometry check.

    The guard looks for a large centered circular driver/magnet structure with
    concentric intensity changes. A strong PCB score suppresses this path so a
    large round capacitor or fan on a board does not become a speaker.
    """
    h,w=gray.shape[:2]
    min_dim=max(1,min(h,w))
    blur=cv2.GaussianBlur(gray,(9,9),1.6)
    min_r=max(20,int(min_dim*.18));max_r=max(min_r+5,int(min_dim*.48))
    circles=cv2.HoughCircles(blur,cv2.HOUGH_GRADIENT,dp=1.2,
                             minDist=max(30,int(min_dim*.14)),param1=120,param2=45,
                             minRadius=min_r,maxRadius=max_r)
    if circles is None:
        return 0,[],{}

    yy,xx=np.ogrid[:h,:w]
    best=None
    for x,y,r in circles[0]:
        x=float(x);y=float(y);r=float(r)
        center_dist=math.hypot(x-w/2,y-h/2)/max(1.0,math.hypot(w/2,h/2))
        if center_dist>.30:
            continue
        mask=(xx-x)**2+(yy-y)**2<=r*r
        inner=(xx-x)**2+(yy-y)**2<=(r*.60)**2
        ring=((xx-x)**2+(yy-y)**2<=(r*.95)**2)&((xx-x)**2+(yy-y)**2>=(r*.75)**2)
        if not np.any(mask) or not np.any(inner) or not np.any(ring):
            continue
        candidate={
            "x":round(x,1),"y":round(y,1),"radius":round(r,1),
            "center_distance":round(center_dist,3),
            "mean":float(gray[mask].mean()),
            "inner_mean":float(gray[inner].mean()),
            "ring_mean":float(gray[ring].mean()),
        }
        key=(1.0-center_dist)+(r/min_dim)
        if best is None or key>best[0]:
            best=(key,candidate)
    if best is None:
        return 0,[],{}

    m=best[1]
    # Hough can invent a large circle from unrelated PCB edges. Require a
    # visible circular perimeter in at least nine of twelve angular sectors.
    edges = cv2.Canny(blur,60,120)
    ey,ex = np.where(edges > 0)
    radii = np.hypot(ex-m["x"],ey-m["y"])
    annulus = (radii >= m["radius"]*.94) & (radii <= m["radius"]*1.06)
    angles = np.mod(np.arctan2(ey[annulus]-m["y"],ex[annulus]-m["x"]),2*np.pi)
    bins = np.bincount((angles/(2*np.pi)*12).astype(int),minlength=12)
    m["perimeter_sector_coverage"] = round(float(np.mean(bins >= 4)),3)
    if m["perimeter_sector_coverage"] < .75:
        return 0,[],m
    # Clutter can fill every angular bin without one physical circular edge.
    # Require a coherent signed brightness step across the circumference.
    angles = np.arange(180,dtype=np.float32) * (2*np.pi/180)
    def radial_sample(factor):
        xs = (m["x"] + m["radius"]*factor*np.cos(angles)).astype(np.float32)
        ys = (m["y"] + m["radius"]*factor*np.sin(angles)).astype(np.float32)
        valid = (xs >= 0) & (xs < w-1) & (ys >= 0) & (ys < h-1)
        values = cv2.remap(blur,xs[None,:],ys[None,:],cv2.INTER_LINEAR)[0].astype(float)
        return values, valid
    inside, valid_in = radial_sample(.95)
    outside, valid_out = radial_sample(1.05)
    valid = valid_in & valid_out
    delta = inside-outside
    coverage = max(np.mean(valid & (delta >= 12)), np.mean(valid & (delta <= -12)))
    m["coherent_boundary_fraction"] = round(float(coverage),3)
    if coverage < .65:
        return 0,[],m
    score=30;evidence=["Large centered circular driver/magnet geometry detected"]
    radius_ratio=float(m["radius"])/min_dim
    if radius_ratio>=.24:score+=15
    elif radius_ratio>=.20:score+=10
    if m["mean"]<=110:
        score+=25;evidence.append("Dark cone-like circular surface detected")
    elif m["mean"]<=135:
        score+=12
    if m["ring_mean"]<=105:
        score+=10;evidence.append("Concentric surround/ring pattern supports loudspeaker geometry")
    if abs(m["inner_mean"]-m["ring_mean"])>=18:
        score+=8;evidence.append("Center-to-surround contrast supports a driver or magnet assembly")
    if board_score<58:score+=10
    else:score-=18
    if .12<=foreground_ratio<=.75:score+=5
    return max(0,min(100,int(score))),evidence,m


def _contact_windows(hsv, gray):
    """Find repeated dark gaps across warm strips adjoining a green surface."""
    budget = 3000
    for turn in range(4):
        g = np.rot90(gray, turn)
        h = np.rot90(hsv, turn)
        green = cv2.inRange(h, (32, 42, 9), (102, 255, 255))
        warm = cv2.inRange(h, (4, 40, 24), (32, 255, 255))
        for size in (64, 96, 144, 216):
            depth = size // 8

            def avg(mask, dy):
                return cv2.boxFilter(mask, cv2.CV_32F, (size, dy), borderType=cv2.BORDER_CONSTANT)
            good = (avg(warm, depth) > 100) & (np.roll(avg(green, depth * 3), depth * 4, axis=0) > 185)
            good[:depth * 6] = False
            for y, x in np.argwhere(good[::4, ::depth]) * [4, depth]:
                if x < size // 2 or x + size // 2 > g.shape[1]:
                    continue
                budget -= 1
                if y + depth // 2 > g.shape[0]:
                    continue
                if budget < 0:
                    return
                roi = g[y - depth // 2:y + depth // 2, x - size // 2:x + size // 2]
                line = roi.mean(axis=0)
                v = line - cv2.blur(line[None, :], (depth | 1, 1))[0]
                spec = np.abs(np.fft.rfft(v)) ** 2
                k = int(np.argmax(spec))
                if not 8 <= k <= 17:
                    continue
                strength = spec[k - 1:k + 2].sum() / (spec.sum() + 1e-06)
                if strength > 0.6 and v.std() > 3:
                    yield (round(float(v.std()), 1), int(k), int(x), int(y), size, turn)

def _possible_contact_row(hsv, gray, *, require_exterior=False):
    """Require separated aligned windows of similar pitch with an intervening dark gap. Review only."""
    seen = {}
    for count, (contrast, k, x, y, size, t) in enumerate(_contact_windows(hsv, gray)):
        if require_exterior:
            # Opposite the green substrate, require a visible non-board margin.
            depth = size // 8
            strip = np.rot90(hsv, t)[y+3*depth:y+5*depth, x-size//2:x+size//2]
            if strip.shape[0] != 2*depth:
                continue
            green = cv2.inRange(strip, (32, 42, 9), (102, 255, 255))
            if cv2.countNonZero(green) > green.size * 0.2:
                continue
        if count >= 1200:
            return False
        group = seen.setdefault((t, size), [])
        for px, py, pk, other in group:
            dx = abs(px - x)
            if dx < size * 1.4 or abs(py - y) > dx * 0.12 or abs(k - pk) > (2 if min(contrast, other) > 8 else 1):
                continue
            n = int(dx)
            xs = np.linspace(px, x, n).astype(int)
            ys = np.linspace(py, y, n).astype(int)
            line = np.rot90(gray, t)[ys, xs].astype(float)
            pitch = size / k
            margin = size // 3
            ref = min(np.median(line[:margin]), np.median(line[-margin:]))
            span = int(1.3 * pitch)
            if np.convolve(line[margin:-margin], np.ones(span) / span, 'valid').min() < ref * 0.55:
                return True
        if len(group) < 160:
            group.append((x, y, k, contrast))
    return False


def classify_object(image_path):
    result={"mode":"unknown","label":"Unknown object","confidence":35,
            "model":"SPIKE Object Gate v0.6",
            "board_likelihood":0,"component_likelihood":0,"camera_module_likelihood":0,
            "speaker_likelihood":0,"evidence":[],"message":"Not enough evidence to run board grading safely."}
    try:
        image=cv2.imread(image_path)
        if image is None:
            result["message"]="Image could not be read."
            return result
        h0,w0=image.shape[:2]
        if max(h0,w0)>1200:
            s=1200.0/max(h0,w0)
            image=cv2.resize(image,(max(1,int(w0*s)),max(1,int(h0*s))),interpolation=cv2.INTER_AREA)
        h,w=image.shape[:2]; area=max(h*w,1)
        hsv=cv2.cvtColor(image,cv2.COLOR_BGR2HSV)
        gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
        edges=cv2.Canny(cv2.GaussianBlur(gray,(5,5),0),55,145)
        edge_ratio=float(cv2.countNonZero(edges)/area)
        color_ratio=_pcb_color_ratio(hsv)

        foreground,foreground_ratio=_largest_foreground(gray)
        bbox_aspect=bbox_fill=0.0; compact=False; rectangularity=0.0
        if foreground is not None:
            x,y,bw,bh=cv2.boundingRect(foreground)
            bbox_aspect=max(bw,bh)/max(min(bw,bh),1)
            bbox_fill=(bw*bh)/area
            rectangularity=cv2.contourArea(foreground)/max(bw*bh,1)
            compact=bbox_aspect<=1.8 and bbox_fill<=0.38

        comps=discriminate_components(image_path)
        ic=int(comps.get("ic_like",0)); cap=int(comps.get("capacitor_like",0))
        contact=int(comps.get("contact_pad_like",0)); block=int(comps.get("transformer_relay_like",0))
        solder=int(comps.get("solder_joint_like",0)); solder_side=int(comps.get("solder_side_likelihood",0))
        major=ic+cap+block
        # Power candidates are supplementary construction evidence, not
        # confirmed component identities. Do not count them as major ICs.
        power_packages=int(comps.get("large_power_package_like",0))
        windings=int(comps.get("magnetic_winding_like",0))
        power_review_support=(
            power_packages>=1 and windings>=1
            and foreground_ratio>=.12 and rectangularity>=.50
            and edge_ratio>=.025 and color_ratio>=.10
        )

        # Structural PCB evidence. Color helps, but no color is mandatory.
        board_score=0
        if foreground_ratio>=0.28: board_score+=22
        elif foreground_ratio>=0.12: board_score+=14
        elif foreground_ratio>=0.05: board_score+=7
        if edge_ratio>=0.075: board_score+=22
        elif edge_ratio>=0.045: board_score+=15
        elif edge_ratio>=0.025: board_score+=8
        if rectangularity>=0.50 and foreground_ratio>=0.10: board_score+=10
        if major>=4: board_score+=18
        elif major>=2: board_score+=12
        elif major>=1: board_score+=6
        if solder_side>=70: board_score+=22
        elif solder_side>=50: board_score+=13
        if solder>=10: board_score+=8
        if contact>=4: board_score+=6
        if color_ratio>=0.22: board_score+=12
        elif color_ratio>=0.10: board_score+=7

        # Borderline black laptop PCB: require multiple independent structural
        # signals, rather than lowering the universal PCB threshold. A dark
        # solder mask is only context, never enough to classify a blank panel.
        # Mounted components or solder/trace evidence must corroborate edges.
        dark_laptop_support = (
            color_ratio >= .10
            and foreground_ratio >= .12
            and edge_ratio >= .025
            and (
                major >= 2
                or solder_side >= 50
                or (contact >= 4 and solder >= 4)
            )
        )
        if dark_laptop_support:
            board_score += 8

        dark_surface = _dark_board_local_edge_ratio(gray, edges)
        # Strong local circuit detail helps only when the component detector
        # independently sees electronic construction; the global threshold
        # and non-PCB/speaker veto remain intact.
        if dark_surface["supported"] and (
            major >= 1 or solder_side >= 40 or
            solder >= 4 or contact >= 4
        ):
            board_score += 16

        # Rescue visibly board-scale circuitry even if mask/substrate color is odd.
        structural_rescue = foreground_ratio>=0.16 and edge_ratio>=0.045 and (major>=2 or solder_side>=55)
        if structural_rescue: board_score+=12
        localized = _localized_pcb_evidence(hsv,edges,comps,w/w0,h/h0)
        if localized["supported"]:
            board_score += 26 if (localized.get("solder_pad_pattern") or {}).get("supported") else 18
        board_score=min(board_score,100)

        component_score=0
        if 0.003<=foreground_ratio<=0.38: component_score+=34
        if compact: component_score+=18
        if edge_ratio>=0.01: component_score+=8
        if major<=1 and solder_side<35: component_score+=12
        if foreground_ratio<0.10: component_score+=10
        component_score=min(component_score,100)

        speaker_score,speaker_evidence,speaker_metrics=_speaker_signature(gray,board_score,foreground_ratio)

        blur=cv2.GaussianBlur(gray,(9,9),1.6)
        min_r=max(5,int(min(h,w)*0.012)); max_r=max(min_r+2,int(min(h,w)*0.11))
        circles=cv2.HoughCircles(blur,cv2.HOUGH_GRADIENT,dp=1.2,minDist=max(18,min_r*2),param1=100,param2=26,minRadius=min_r,maxRadius=max_r)
        circle_count=0 if circles is None else len(circles[0])
        camera_score=0
        if component_score>=55 and compact: camera_score+=35
        if circle_count>=1: camera_score+=35
        if bbox_aspect and bbox_aspect<=1.45: camera_score+=10
        if board_score>=55 or solder_side>=50 or major>=3: camera_score-=30
        camera_score=max(0,min(camera_score,100))

        result.update({"board_likelihood":int(board_score),"component_likelihood":int(component_score),
                       "camera_module_likelihood":int(camera_score),"speaker_likelihood":int(speaker_score),
                       "metrics":{"pcb_color_support_ratio":round(color_ratio,4),"foreground_ratio":round(foreground_ratio,4),
                                  "edge_ratio":round(edge_ratio,4),"foreground_rectangularity":round(rectangularity,3),
                                  "circle_count":int(circle_count),"speaker_signature":speaker_metrics,
                                  "ic_like":ic,"capacitor_like":cap,"contact_pad_like":contact,
                                  "solder_joint_like":solder,"solder_side_likelihood":solder_side,"power_block_like":block}})
        result["metrics"]["localized_pcb_evidence"] = localized
        result["metrics"]["dark_surface_local_evidence"] = dark_surface

        # Speaker guard runs before PCB/component routing, but only on a strong
        # large-scale circular signature. It deliberately makes no magnet-chemistry claim.
        if (speaker_score>=82 and speaker_score>=max(component_score,board_score-5)
                and not localized["supported"]):
            result.update({"mode":"component","label":"Speaker / audio driver",
                           "confidence":max(82,min(97,speaker_score)),
                           "evidence":speaker_evidence,
                           "message":"Speaker/audio-driver geometry is stronger than PCB evidence. Board grading was intentionally skipped; magnet chemistry remains unverified."})
            return result

        if board_score>=58 and board_score>=component_score+3:
            result["mode"]="board"; result["label"]="Circuit board / PCB"; result["confidence"]=max(60,min(97,board_score))
            ev=[]
            if foreground_ratio>=0.12: ev.append("Board-scale foreground geometry detected")
            if edge_ratio>=0.025: ev.append("Circuit-detail edge density supports PCB construction")
            if major: ev.append(f"Electronic component population detected ({major} major candidates)")
            if solder_side>=55: ev.append(f"PCB solder/trace-side pattern detected ({solder_side}% likelihood)")
            if color_ratio>=0.10: ev.append("PCB substrate/solder-mask color support detected")
            if localized["supported"]: ev.append("Circuit detail on an isolated PCB surface supports routing independently of background size")
            result["evidence"]=ev or ["Multiple PCB construction signals agree"]
            result["message"]="Board evidence is strong enough to continue into Board Sense grading."
            return result

        # Non-grading review route for the reverse side of dark, irregular PCBs.
        # This does NOT confirm board identity: neither colored substrate nor
        # internal edges establishes components, pads, or recoverable material.
        # Keep object gate's original >=58 verified-board threshold unchanged.
        review_candidate = (
            dark_surface["supported"]
            and dark_surface["edge_ratio"] >= .065
            and .10 <= dark_surface["surface_ratio"] <= .45
            and foreground_ratio >= .12
            and rectangularity >= .50
            and board_score >= 40
            and speaker_score < 82
            and component_score < 58
        )
        result["metrics"]["power_construction_review"] = {
            "supported": bool(power_review_support),
            "power_package_candidates": power_packages,
            "winding_candidates": windings,
        }
        if (power_review_support and board_score>=40 and speaker_score<82
                and camera_score<65 and component_score<58):
            result.update({
                "mode":"pcb_review",
                "label":"Possible populated power PCB / manual verification required",
                "confidence":min(49,max(30,int(board_score))),
                "evidence":["Board-scale geometry and circuit texture",
                            "Power-package and winding candidates require confirmation"],
                "message":"Possible power PCB. Inspect both sides; automatic grading remains withheld until PCB identity is confirmed.",
            })
            return result

        if review_candidate:
            result.update({
                "mode": "pcb_review",
                "label": "PCB-like object / manual verification required",
                "confidence": min(49, max(30, int(board_score))),
                "evidence": [
                    "Dark board-scale surface with localized internal edge patterns",
                    "Electronic components, solder joints, and board identity NOT confirmed",
                ],
                "message": "Possible PCB construction detected, but insufficient independent evidence for automated grading. Inspect both sides or use the verified multi-photo case.",
            })
            return result

        if camera_score>=65:
            result.update({"mode":"component","label":"Phone camera / optical module","confidence":max(65,min(94,camera_score)),
                           "evidence":["Compact loose electronic module detected","Circular lens-like structure detected","Insufficient whole-PCB structural evidence"],
                           "message":"Component mode selected; board-specific grading was intentionally skipped."})
            return result
        if component_score>=58 and board_score<55:
            result.update({"mode":"component","label":"Loose electronic component / module","confidence":max(58,min(90,component_score)),
                           "evidence":["Compact foreground object detected","Insufficient whole-PCB structural evidence"],
                           "message":"Component mode selected; board-specific grading was intentionally skipped."})
            return result
        if _possible_contact_row(hsv, gray):
            result.update(mode="pcb_review", label="Possible edge-connector board",
                          confidence=min(49, max(30, board_score)),
                          evidence=["Two aligned repeating contact-like patterns with a gap"],
                          message="Show the full component side and connector in even light. Grade withheld.")
            result["metrics"]["possible_contact_row"] = True
            return result
        result["confidence"]=max(30,min(57,max(board_score,component_score,speaker_score)))
        result["evidence"]=["Input does not yet meet the confidence threshold for board or component mode."]
        return result
    except Exception as exc:
        print(f"[Object Gate Error] {exc}")
        result["message"]="Object gate could not classify the image safely."
        return result
