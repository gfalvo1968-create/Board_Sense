import base64
"""Board Blueprint v1.1: PCB-bound regions plus single-frame identity protection."""
from pathlib import Path
import math
import cv2
import numpy as np
from routes.board_motherboard import detect_motherboard
from routes.frame_identity_gate import inspect_frame
from routes.board_region import board_region_mask, region_on_board

LABELS={"IC-like package":"IC / Logic Package","Power block / transformer / relay-like":"Power / Transformer / Relay","Capacitor-like round component":"Capacitor / Power Component","Plated contact / keypad pad":"Likely Plated Contact Zone","Gold finger / edge contact":"Gold Finger / Edge Contact","Motherboard slot / socket bank":"Long Board Connector / Slot","Rear I/O / connector bank":"Board Edge Connector Zone","Board-edge connector bank":"Board Edge Connector Zone","Copper-wound magnetic candidate":"Copper-wound magnet candidate","Large power package / module candidate":"Large power package / module candidate"}
TYPE_PRIORITY={"Motherboard slot / socket bank":9.0,"Rear I/O / connector bank":8.5,"Board-edge connector bank":8.5,"Gold finger / edge contact":8.0,"Plated contact / keypad pad":7.0,"Large power package / module candidate":6.0,"Copper-wound magnetic candidate":5.5,"IC-like package":5.0,"Power block / transformer / relay-like":4.5,"Capacitor-like round component":1.0}
CONTEXT_NOTES={"Motherboard slot / socket bank":"Repeated long connector geometry detected. PC context is not independently strong enough to call this a DIMM or expansion slot.","Rear I/O / connector bank":"Dense edge connector geometry detected. Kept generic because edge connectors also occur on many equipment families.","Board-edge connector bank":"Repeated aligned connector bodies are independently proven along a meaningful PCB-perimeter run.","Gold finger / edge contact":"Contact geometry is a recovery cue only; metal content is not visually assayed.","Copper-wound magnetic candidate":"Copper-bearing magnetic structure candidate. Confirm coil/voice-coil geometry and object context before assigning recovery value."}

def _confidence(r):
 try:v=float(r.get("confidence",0))
 except(TypeError,ValueError):return 0.0
 return v/100 if v>1 else v

def _iou(a,b):
 ax1,ay1=a["x"],a["y"];ax2,ay2=ax1+a["w"],ay1+a["h"];bx1,by1=b["x"],b["y"];bx2,by2=bx1+b["w"],by1+b["h"];iw=max(0,min(ax2,bx2)-max(ax1,bx1));ih=max(0,min(ay2,by2)-max(ay1,by1));inter=iw*ih;union=a["w"]*a["h"]+b["w"]*b["h"]-inter;return inter/union if union else 0

def _component_geometry_guard(r,image_w=None,image_h=None):
 r=dict(r);t=r.get("type","Detected region");w=max(1,int(r.get("w",1)));h=max(1,int(r.get("h",1)));ratio=max(w,h)/max(1,min(w,h));conf=_confidence(r)
 if t=="Capacitor-like round component" and ratio>1.65:r["type"]="IC-like package";r["geometry_guard"]="Capacitor label vetoed: region is too elongated/rectangular for a round-component call."
 if t=="Power block / transformer / relay-like" and ratio>2.8 and conf<.90:r["type"]="IC-like package";r["geometry_guard"]="Power-block label vetoed: thin rectangular geometry is more consistent with a logic package."
 if t in("Rear I/O / connector bank","Board-edge connector bank","Motherboard slot / socket bank") and image_w and image_h:
  bounds=r.get('pcb_bounds') or {'x':0,'y':0,'w':image_w,'h':image_h};bx,by,bw,bh=bounds['x'],bounds['y'],bounds['w'],bounds['h']
  x=max(0,int(r.get("x",0)));y=max(0,int(r.get("y",0)));area_ratio=(w*h)/max(1,bw*bh);margin=max(10,int(min(bw,bh)*.055));side=r.get("edge_side")
  distances={"left":max(0,x-bx),"right":max(0,bx+bw-(x+w)),"top":max(0,y-by),"bottom":max(0,by+bh-(y+h))};nearest=min(distances,key=distances.get);near_edge=distances[nearest]<=margin
  side_consistent=bool(side in distances and distances[side]<=margin)
  narrow_strip=(w<=bw*.24) if side in("left","right") else((h<=bh*.24) if side in("top","bottom") else False)
  explicit_proof=bool(r.get("geometry_proof") and r.get('pcb_bounds'))
  if t=="Board-edge connector bank" and (not explicit_proof or not near_edge or not side_consistent or not narrow_strip or area_ratio>.10):
   r["type"]="Unconfirmed connector region";r["geometry_guard"]="Edge-connector label withheld: repeated aligned bodies and the PCB perimeter were not independently proven."
  elif t=="Rear I/O / connector bank" and (not near_edge or not side_consistent or not narrow_strip or area_ratio>.10):
   r["type"]="Unconfirmed connector region";r["geometry_guard"]="Edge-connector label withheld: region lacks a narrow, side-specific PCB-perimeter geometry proof."
  elif t=="Motherboard slot / socket bank" and area_ratio>.24:r["type"]="IC-like package";r["geometry_guard"]="Slot-bank label vetoed: candidate occupies too much board area for a plausible connector/slot bank."
 return r

def _rank_regions(regions,image_area,image_w,image_h,limit=16):
 ranked=[]
 for raw in regions or []:
  r=_component_geometry_guard(raw,image_w,image_h);r["x"]=max(0,int(r.get("x",0)));r["y"]=max(0,int(r.get("y",0)));r["w"]=max(1,int(r.get("w",1)));r["h"]=max(1,int(r.get("h",1)));t=r.get("type","Detected region");ar=r["w"]*r["h"]/max(1,image_area);r["_blueprint_score"]=TYPE_PRIORITY.get(t,1)+_confidence(r)*4+min(1.5,math.sqrt(max(0,ar))*5);ranked.append(r)
 ranked.sort(key=lambda r:r["_blueprint_score"],reverse=True);selected=[];counts={}
 for r in ranked:
  t=r.get("type","Detected region")
  if t=="Capacitor-like round component":per_limit=2
  elif t=="IC-like package":per_limit=12
  else:per_limit=4
  if counts.get(t,0)>=per_limit or any(_iou(r,k)>.42 for k in selected):continue
  selected.append(r);counts[t]=counts.get(t,0)+1
  if len(selected)>=limit:break
 return selected

def _outline_withheld_reference(image):
 """A bounded, oriented derivative, never an annotated or verified map.

 Called only after the single-frame guard passes and the PCB outline fails.
 The input is the same working image used for all detectors.
 """
 result={"available":False,"message":"Blueprint withheld: PCB outline could not be isolated from the photo background. Retake against a plain contrasting surface.","component_index":[],"board_region_guard":{"active":True}}
 h,w=image.shape[:2]
 factor=min(1.0,1200.0/max(h,w))
 preview=cv2.resize(image,(max(1,round(w*factor)),max(1,round(h*factor))),interpolation=cv2.INTER_AREA) if factor<1 else image
 try:
  ok,encoded=cv2.imencode(".jpg",preview,[int(cv2.IMWRITE_JPEG_QUALITY),82])
 except cv2.error:
  return result
 if ok:
  result.update({"delivery_mode":"inline_reference_no_store","image_url":"data:image/jpeg;base64,"+base64.b64encode(encoded.tobytes()).decode("ascii"),"marker_count":0,"coordinate_space":{"kind":"source_image_pixels","width":w,"height":h,"preview_width":int(preview.shape[1]),"preview_height":int(preview.shape[0])}})
 return result

def _inspection_contact_row(image, board_mask):
 """Locate repeated exposed pads beside an independently isolated PCB surface."""
 h,w=image.shape[:2]
 hsv=cv2.cvtColor(image,cv2.COLOR_BGR2HSV)
 warm=cv2.inRange(hsv,np.array([10,55,120]),np.array([26,255,255]))
 warm=cv2.morphologyEx(warm,cv2.MORPH_OPEN,np.ones((9,2),np.uint8))
 contours,_=cv2.findContours(warm,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
 pads=[]
 for contour in contours:
  x,y,rw,rh=cv2.boundingRect(contour)
  if not (w*.004<=rw<=w*.025 and h*.025<=rh<=h*.075 and rh>=rw*2.5):continue
  if cv2.contourArea(contour)/max(1,rw*rh)<.35:continue
  # The pad must join the PCB at its inner end; background stripes cannot qualify.
  probe=board_mask[max(0,y-int(rh*.35)):min(h,y+int(rh*.35)),x:x+rw]
  if probe.size and np.count_nonzero(probe)/probe.size>=.15:pads.append((x,y,rw,rh))
 best=[]
 for anchor in pads:
  aligned=sorted((p for p in pads if abs(p[1]-anchor[1])<=max(6,anchor[3]*.17) and abs(p[3]-anchor[3])<=max(7,anchor[3]*.20)),key=lambda p:p[0])
  run=[]
  for pad in aligned:
   if run and pad[0]-run[-1][0]>max(35,run[-1][2]*3.2):
    if len(run)>len(best):best=run
    run=[]
   run.append(pad)
  if len(run)>len(best):best=run
 if len(best)<12:return None
 xs=np.array([p[0] for p in best]);spacing=np.diff(xs)
 if np.median(spacing)<=0 or np.count_nonzero(spacing<=np.median(spacing)*1.55)<len(spacing)*.7:return None
 x=min(p[0] for p in best);y=min(p[1] for p in best)
 return {"type":"Edge contact row candidate","x":x,"y":y,"w":max(p[0]+p[2] for p in best)-x,"h":max(p[1]+p[3] for p in best)-y,"confidence":None,"inspection_only":True}

def generate_blueprint(image_path,component_regions,output_dir,edge_row_review=False):
 image=cv2.imread(str(image_path))
 if image is None:return{"available":False,"message":"Blueprint could not read the uploaded image."}
 frame_gate=inspect_frame(str(image_path));frame_version=frame_gate.get("version","SPIKE Single-Frame Board Identity Gate")
 if frame_gate.get("block_analysis"):
  return{"available":False,"message":"Blueprint withheld: more than one physical board or overlapping PCB regions may be present in this photo. Retake with exactly one board in frame.","component_index":[],"frame_identity_gate":frame_gate,"mode":"Board Blueprint v1.1 + "+frame_version}
 mask=board_region_mask(image)
 if not cv2.countNonZero(mask):return _outline_withheld_reference(image)
 motherboard=detect_motherboard(str(image_path));all_regions=list(component_regions or [])+list(motherboard.get("structure_regions",[]));supported=[r for r in all_regions if region_on_board(mask,r)]
 if edge_row_review:
  candidate=_inspection_contact_row(image,mask)
  if candidate:supported.append(candidate);all_regions.append(candidate)
 h,w=image.shape[:2];area=w*h;thickness=max(2,int(max(w,h)/720));fs=max(.55,min(1.05,max(w,h)/1500));radius=max(15,int(max(w,h)/62));selected=_rank_regions(supported,area,w,h);index=[]
 for n,r in enumerate(selected,1):
  x=min(w-1,r["x"]);y=min(h-1,r["y"]);rw=min(r["w"],max(1,w-x));rh=min(r["h"],max(1,h-y));cx=min(w-radius-2,max(radius+2,x+rw//2));cy=min(h-radius-2,max(radius+2,y+rh//2));cv2.rectangle(image,(x,y),(x+rw-1,y+rh-1),(0,255,255),thickness);cv2.circle(image,(cx,cy),radius,(0,0,0),-1);cv2.circle(image,(cx,cy),radius,(0,255,255),thickness);text=str(n);(tw,th),_=cv2.getTextSize(text,cv2.FONT_HERSHEY_SIMPLEX,fs,thickness);cv2.putText(image,text,(cx-tw//2,cy+th//2),cv2.FONT_HERSHEY_SIMPLEX,fs,(0,255,255),thickness,cv2.LINE_AA);t=r.get("type","Detected region");item={"number":n,"label":LABELS.get(t,t),"detector_label":t,"confidence":r.get("confidence"),"importance":round(r.get("_blueprint_score",0),2),"box":{"x":x,"y":y,"w":rw,"h":rh}}
  if t in CONTEXT_NOTES:item["context_guard"]=CONTEXT_NOTES[t]
  if r.get("inspection_only"):item["inspection_only"]=True;item["context_guard"]="Repeated exposed contact shapes beside the PCB. Plating and metal content are unverified; this marker does not affect grade or value."
  if r.get("geometry_guard"):item["geometry_guard"]=r["geometry_guard"]
  index.append(item)
 max_side=1200
 if max(image.shape[:2])>max_side:
  factor=max_side/float(max(image.shape[:2]))
  image=cv2.resize(image,(max(1,round(w*factor)),max(1,round(h*factor))),interpolation=cv2.INTER_AREA)
 encoded_ok,encoded=cv2.imencode(".jpg",image,[int(cv2.IMWRITE_JPEG_QUALITY),82])
 if not encoded_ok:return{"available":False,"message":"Blueprint image could not be encoded.","component_index":[]}
 inline_image="data:image/jpeg;base64,"+base64.b64encode(encoded.tobytes()).decode("ascii")
 return{"available":True,"image_url":inline_image,"delivery_mode":"inline_no_store","coordinate_space":{"kind":"source_image_pixels","width":w,"height":h,"preview_width":int(image.shape[1]),"preview_height":int(image.shape[0])},"component_index":index,"marker_count":len(index),"candidate_region_count":len(all_regions),"mode":"Board Blueprint v1.1 + PCB Region Guard v0.1 + Density-Aware Marker Guard v0.1 + Context Guard v0.1 + Component Guard v0.6 + "+frame_version,"frame_identity_gate":frame_gate,"board_region_guard":{"active":True,"rejected_background_regions":len(all_regions)-len(supported),"rule":"Markers require a supported PCB outline; the photo border is not a board edge."},"context_guard":{"active":True,"rule":"Generic geometry stays generic until equipment-specific evidence independently earns a subtype label.","motherboard_structure_score":motherboard.get("motherboard_structure_score",0)},"component_guard":{"active":True,"rule":"Board-edge connector labels require explicit repeated, aligned connector-body proof across a meaningful PCB-perimeter run."},"density_guard":{"active":True,"rule":"Dense logic boards may show multiple independent IC markers; one representative marker no longer suppresses the rest of the population."},"note":"Numbered boxes are constrained to the supported PCB region. Package and connector labels remain inspection candidates; composition and metal content are not visually assayed."}

