"""Inspection-only connector comparison. Never proves identity or metal content."""
from itertools import islice
import cv2
import numpy as np
from routes.object_gate import _contact_windows
from routes.frame_identity_gate import inspect_frame


def connector_profile(path):
    image = cv2.imread(path)
    if image is None:
        return None
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    surface = cv2.inRange(hsv, (28,45,20), (135,255,255))
    k = max(3, (min(surface.shape)//100) | 1)
    surface = cv2.morphologyEx(surface, cv2.MORPH_CLOSE, np.ones((k,k),np.uint8), iterations=2)
    windows = list(islice(_contact_windows(hsv, gray), 1200))
    candidates = []
    for turn in range(4):
        rows = np.array([(x,y,size/count) for _,count,x,y,size,t in windows if t == turn])
        if len(rows) < 20:
            continue
        center = np.median(rows, axis=0)
        rows = rows[np.abs(rows[:,1]-center[1]) < 3*center[2]]
        if len(rows) < 20:
            continue
        contours = cv2.findContours(np.rot90(surface,turn).copy(), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        boards = [c for c in contours if cv2.contourArea(c) >= .025*surface.size]
        if len(boards) != 1:
            continue
        x,y,w,h = cv2.boundingRect(boards[0])
        cx,cy,pitch = np.median(rows,axis=0)
        if w < 1.6*h or abs(cy-y-h) > .24*h or np.ptp(rows[:,0]) < .22*w:
            continue
        if np.std(rows[:,2]) > .22*pitch:
            continue
        candidates.append(dict(length_in_pitches=round(float(w/pitch),2),
                               offset=round(float((cx-x)/w),3)))
    return candidates[0] if len(candidates)==1 else None


def attach_profile(result, path):
    gate = result.get("object_gate") or {}
    if gate.get("mode") == "pcb_review" and (gate.get("metrics") or {}).get("possible_contact_row"):
        result["frame_identity_gate"] = inspect_frame(path)
    elif not (result.get("visual") or {}).get("edge_row_review"):
        return
    result["connector_profile"] = connector_profile(path)


def compatible(front, back):
    for view in (front, back):
        frame = (view.get("board_blueprint") or {}).get("frame_identity_gate") or view.get("frame_identity_gate") or {}
        if frame.get("status") != "SINGLE_BOARD_NOT_CONTRADICTED" or frame.get("block_analysis"):
            return False
    if (front.get("object_gate") or {}).get("mode") != "board" or not (front.get("visual") or {}).get("edge_row_review"):
        return False
    if not ((back.get("object_gate") or {}).get("metrics") or {}).get("possible_contact_row"):
        return False
    a,b = front.get("connector_profile"), back.get("connector_profile")
    if not a or not b:
        return False
    small,large = sorted((a["length_in_pitches"],b["length_in_pitches"]))
    return (small >= 25 and large <= small*1.1 and
            abs(a["offset"]+b["offset"]-1) <= .09 and
            (a["offset"]-.5)*(b["offset"]-.5) < -.015)
