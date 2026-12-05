from fastapi import FastAPI, UploadFile, File, Form, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path
from typing import List, Optional
import uvicorn
import os
import shutil
from ecosystem import get_ecosystem
from routes.board_analyzer import analyze_board
from routes.multi_board_independent import analyze_single_or_independent_boards
from routes.frame_identity_gate import inspect_frame
from routes.pair_reasoner import reconcile_pair
from routes.pair_decision_guard import guard_pair
from routes.spike_evidence_packet import build_evidence_packet
from routes.case_reasoner import reconcile_case
from routes import correction_rpc, free_usage_gate as usage_gate
from routes.photo_overlap_diagnostics import examine_photo_overlap, exact_duplicate_pairs, near_identical_jpeg_pairs
from routes.inspection_target import parse_inspection_target, apply_inspection_target
from routes.free_usage_gate import check_free_board_allowance, record_free_board_use, free_gate_payload, _is_authorized_tester
from recovery_lab.core.time_value import compare_paths
from routes.grade import router as grade_router
from routes.irm_core import router as irm_router
from routes.market_bridge import router as market_router
from routes.reference_loader import load_reference_data
from routes.upload_security import UploadBodyLimitMiddleware, PrivateResponseNoStoreMiddleware, validated_board_images
from routes.origin_security import OriginProtectionMiddleware
from routes.recovered_library_status import router as recovered_library_router

app = FastAPI(title="Board Sense")
app.add_middleware(UploadBodyLimitMiddleware)
app.add_middleware(OriginProtectionMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://gfalvo1968-create.github.io", "https://boardsense.scrapradarfamily.com", "https://scrap-radar-family-phase7c-test.vercel.app"] + (["https://scrap-radar-family-phase7c-test-n53116z60.vercel.app", "https://scrap-radar-family-phase7c-test-o1c4ek8ma.vercel.app", "https://scrap-radar-family-phase7c-test-5aw9xpgny.vercel.app", "https://scrap-radar-family-phase7c-test-8zzqslp2q.vercel.app", "https://spike-srf-staging.vercel.app"] if os.getenv("RAILWAY_ENVIRONMENT_NAME") == "staging" else []),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)
# Outermost: include no-store on success, validation failures, and quota/origin denials.
app.add_middleware(PrivateResponseNoStoreMiddleware)


@app.on_event("startup")
def startup_event():
    load_reference_data()


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "Static"
DATA_DIR = BASE_DIR / "data"
IMAGE_DIR = DATA_DIR / "Images"
BLUEPRINT_DIR = DATA_DIR / "Blueprints"
IMAGE_DIR.mkdir(parents=True, exist_ok=True)
BLUEPRINT_DIR.mkdir(parents=True, exist_ok=True)
MULTI_BOARD_CROP_DIR = IMAGE_DIR / "multi_board_crops"
MULTI_BOARD_CROP_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/Static", StaticFiles(directory=STATIC_DIR), name="Static")
app.include_router(grade_router)
app.include_router(irm_router)
app.include_router(market_router)
app.include_router(recovered_library_router)


@app.get("/")
async def root():
    return FileResponse(BASE_DIR / "index.html")


@app.get("/ecosystem")
def ecosystem_data():
    return get_ecosystem()


@app.get("/health")
def health():
    """Deployment probe; no scan, visitor data or private contacts."""
    return {"status": "ok", "service": "Board Sense", "release": "board-speaker-routing-v0.1", "processor_markings_reader": bool(shutil.which("tesseract"))}


@app.get("/free-usage")
def free_usage(request: Request):
    """Return today's anonymous free-board allowance without consuming it."""
    decision = check_free_board_allowance(request)
    if decision.reason == "usage_backend_unavailable":
        return JSONResponse(status_code=503, content=free_gate_payload(decision))
    return {"status": "success", "free_usage": decision.as_dict()}


def _economics_payload(**values):
    return {k: v for k, v in values.items() if v is not None}


def _spike_target_rank(result):
    t = (result or {}).get("inspection_target") or {}
    status = t.get("status")
    rank = {"target_candidate": 3, "target_area_candidate": 2, "target_not_confirmed": 1}.get(status, 0)
    vt = t.get("visual_target") or {}
    visual = float(vt.get("confidence") or 0)
    role_bonus = 1 if (result or {}).get("spike_role") == "closeup" else 0
    spike = (result or {}).get("spike_glass") or {}
    generic = float(spike.get("confidence") or 0)
    return (rank, visual, role_bonus, generic)


def _gate_or_block(request: Request):
    decision = check_free_board_allowance(request)
    if decision.allowed:
        return None
    status_code = 503 if decision.reason == "usage_backend_unavailable" else 429
    return JSONResponse(status_code=status_code, content=free_gate_payload(decision))


def _claim_or_block(request: Request, mode: str):
    usage = record_free_board_use(request, mode)
    blocked = None
    if not usage.allowed:
        status_code = 503 if usage.reason == "usage_backend_unavailable" else 429
        blocked = JSONResponse(status_code=status_code, content=free_gate_payload(usage))
    return usage, blocked


def _attach_usage(result: dict, usage):
    result["free_usage"] = usage.as_dict()
    return result


def _multi_board_tester_preview_enabled():
    """Preview never enabled in public production, regardless of flags."""
    return (
        os.getenv("BOARD_SENSE_MULTI_BOARD_PREVIEW", "").lower() == "enabled"
        and os.getenv("BOARD_SENSE_ENV", "").lower() != "production"
        and os.getenv("RAILWAY_ENVIRONMENT_NAME", "").lower() != "production"
    )


@app.get("/multi-board-capabilities")
def multi_board_capabilities():
    """Public capability status, no credentials, images or quota state."""
    return {"status": "ok", "tester_preview_enabled": _multi_board_tester_preview_enabled()}


@app.post("/analyze-multi")
async def analyze_multi_board_tester_route(request: Request, file: UploadFile = File(...)):
    """Behind-the-scenes staging-only test of the ordinary Scan Board workflow.

    Not a customer bulk-scanning option. Requires authorized tester key;
    public one-board/day quota is never exchanged for multiple grades.
    """
    if not _multi_board_tester_preview_enabled():
        raise HTTPException(status_code=404, detail="Private scan preview is unavailable.")
    if not _is_authorized_tester(request):
        raise HTTPException(status_code=403, detail="Authorized tester access required.")
    with validated_board_images([file], IMAGE_DIR) as paths:
        result = await run_in_threadpool(analyze_single_or_independent_boards, str(paths[0]))
    result["status_message"] = (
        "Normal scan automatically separates proven multiple boards; otherwise "
        "returns one board or Manual Review. No combined multi-board grade."
    )
    return result


@app.post("/analyze")
async def analyze_board_route(request: Request, file: UploadFile = File(...), inspection_target: Optional[str] = Form(None)):
    # Staging instrumentation: no filename, IP address, or image content in logs.
    blocked = await run_in_threadpool(_gate_or_block, request)
    if blocked is not None:
        return blocked
    with validated_board_images([file], IMAGE_DIR) as paths:
        # A public free scan represents ONE physical board, not one photo.
        # In the staging preview, reject proven multiple boards BEFORE claiming
        # any daily allowance. Do not use the tester-only split pathway here.
        if _multi_board_tester_preview_enabled():
            frame = await run_in_threadpool(inspect_frame, str(paths[0]))
            if frame.get("status") == "MULTIPLE_BOARDS_OR_OVERLAP_SUSPECTED":
                return {
                    "status": "multi_board_requires_separate_scans",
                    "board_count": None,
                    "grade": None,
                    "reports": [],
                    "message": (
                        "SPIKE detected more than one board in this photograph. "
                        "One free analysis covers one physical board. "
                        "Please photograph one board at a time. "
                        "This rejected photo has not used your free analysis."
                    ),
                    "credit_consumed": False,
                }
        usage, blocked = await run_in_threadpool(_claim_or_block, request, "single_board")
        if blocked is not None:
            return blocked
        file_path = paths[0]
        # CPU-heavy image analysis must not block the async event loop.
        result = await run_in_threadpool(analyze_board, str(file_path))
        target_packet = parse_inspection_target(inspection_target)
        if target_packet:
            result = apply_inspection_target(result, target_packet, str(file_path))
        result["status"] = "success"
        result["board"] = file.filename
        result["spike_evidence"] = build_evidence_packet(result)
    return _attach_usage(result, usage)


@app.post("/analyze-spike-pair")
async def analyze_spike_pair_route(
    request: Request,
    context: UploadFile = File(...),
    closeup: Optional[UploadFile] = File(None),
    inspection_target: Optional[str] = Form(None),
):
    blocked = _gate_or_block(request)
    if blocked:
        return blocked
    target_packet = parse_inspection_target(inspection_target)
    uploads = [("context", context)]
    if closeup is not None:
        uploads.append(("closeup", closeup))
    views = []
    with validated_board_images([upload for _, upload in uploads], IMAGE_DIR) as paths:
        usage, blocked = _claim_or_block(request, "spike_two_photo_one_board")
        if blocked is not None:
            return blocked
        for (role, upload), path in zip(uploads, paths):
            result = analyze_board(str(path))
            if target_packet:
                result = apply_inspection_target(result, target_packet, str(path))
            result["status"] = "success"
            result["board"] = upload.filename
            result["spike_role"] = role
            # Explicit semiconductor-target closeups only. No new upload,
            # external lookup, grading authority or allowance change.
            if role == "closeup" and str((target_packet or {}).get("sourceId") or "").lower() == "semiconductor":
                from routes.ic_marking_inspection import inspect_ic_markings
                result["ic_marking_inspection"] = await run_in_threadpool(inspect_ic_markings, str(path))
            # Recovered Test 098 experiment is isolated from normal recognition,
            # economics and the identity gate. Explicit staging tester only.
            if os.getenv("RAILWAY_ENVIRONMENT_NAME") == "staging" and os.getenv("BOARD_SENSE_ENV", "").lower() != "production" and _is_authorized_tester(request):
                from routes.spike_package_refinement import inspect_refinement
                try:
                    result["package_refinement"] = await run_in_threadpool(
                        inspect_refinement, str(path), result.get("component_intelligence") or {})
                except Exception:
                    result["package_refinement"] = {"status": "unavailable", "inspection_only": True, "candidates": []}
            result["spike_evidence"] = build_evidence_packet(result)
            views.append(result)
    selected = max(views, key=_spike_target_rank) if target_packet else max(
        views, key=lambda r: float(((r.get("spike_glass") or {}).get("confidence")) or 0)
    )
    summary = []
    for view in views:
        spike = view.get("spike_glass") or {}
        top = spike.get("top_match") or {}
        target = view.get("inspection_target") or {}
        summary.append(
            {
                "role": view.get("spike_role"),
                "board": view.get("board"),
                "generic_label": top.get("label"),
                "generic_confidence": spike.get("confidence"),
                "target_status": target.get("status"),
                "target_confidence": ((target.get("visual_target") or {}).get("confidence")),
            }
        )
    payload = {
        "status": "success",
        "mode": "spike_two_photo",
        "photo_count": len(views),
        "views": views,
        "combined": selected,
        "selected_role": selected.get("spike_role"),
        "pair_summary": summary,
        "integrity_rule": "Two-photo Spike Glass compares context and close-up evidence for one inspection target. It does not merge board economics or manufacture composition/value.",
    }
    return _attach_usage(payload, usage)


@app.post("/analyze-pair")
async def analyze_board_pair_route(request: Request, side_a: UploadFile = File(...), side_b: UploadFile = File(...)):
    blocked = _gate_or_block(request)
    if blocked:
        return blocked
    with validated_board_images([side_a, side_b], IMAGE_DIR) as paths:
        usage, blocked = _claim_or_block(request, "two_sided_one_board")
        if blocked is not None:
            return blocked
        result_a = analyze_board(str(paths[0]))
        result_b = analyze_board(str(paths[1]))
    result_a["spike_evidence"] = build_evidence_packet(result_a)
    result_b["spike_evidence"] = build_evidence_packet(result_b)
    paired = guard_pair(result_a, result_b, reconcile_pair(result_a, result_b))
    paired["spike_evidence"] = build_evidence_packet(paired)
    paired["model"] = "Board Sense v2.3 + SPIKE Verification v0.1 + Pair Reasoner v1.1"
    payload = {
        "status": "success",
        "mode": "two_sided_same_board",
        "side_a": result_a,
        "side_b": result_b,
        "paired": paired,
    }
    return _attach_usage(payload, usage)


@app.post("/analyze-case")
async def analyze_board_case_route(
    request: Request,
    files: List[UploadFile] = File(...),
    current_sell_whole_value: Optional[float] = Form(None, ge=0, allow_inf_nan=False),
    intact_sell_whole_value: Optional[float] = Form(None, ge=0, allow_inf_nan=False),
    partial_recovered_value: Optional[float] = Form(None, ge=0, allow_inf_nan=False),
    partial_residual_value: Optional[float] = Form(None, ge=0, allow_inf_nan=False),
    partial_minutes: Optional[float] = Form(None, ge=0, allow_inf_nan=False),
    partial_costs: Optional[float] = Form(None, ge=0, allow_inf_nan=False),
    full_recovery_value: Optional[float] = Form(None, ge=0, allow_inf_nan=False),
    full_minutes: Optional[float] = Form(None, ge=0, allow_inf_nan=False),
    full_costs: Optional[float] = Form(None, ge=0, allow_inf_nan=False),
    operator_same_board_confirmation: bool = Form(False),
    item_kind: str = Form("auto"),
    reference_inspection: bool = Form(False),
    correction_receipt: Optional[str] = Form(None),
):
    """Analyze 2-6 photos of one physical board and consume one daily free-board allowance."""
    retry = correction_receipt is not None
    review = (correction_rpc.enabled() and not _is_authorized_tester(request)
              and item_kind == "auto" and 3 <= len(files) <= 6
              and not reference_inspection and not operator_same_board_confirmation)
    if retry and not review:
        raise HTTPException(status_code=403, detail="Correction unavailable for this case.")
    if not retry:
        blocked = await run_in_threadpool(_gate_or_block, request)
        if blocked:
            return blocked
    claim_id = None
    view_digests = None
    if item_kind not in ("auto", "processor"):
        raise HTTPException(status_code=422, detail="Choose automatic board analysis or loose processor inspection.")
    if len(files) < 2 or len(files) > 6:
        return {"status": "error", "message": "Choose between 2 and 6 photos of the same board."}
    reference_review = None
    if reference_inspection:
        from routes.recovered_live_inspection import staging_enabled
        if not staging_enabled() or not _is_authorized_tester(request):
            raise HTTPException(status_code=403, detail="Private staging inspection unavailable.")
    results = []
    with validated_board_images(files, IMAGE_DIR) as paths:
        # Cheap exact-upload validation only, before quota reservation or AI work.
        # Keep post-claim identity checks and atomic quota reservation unchanged.
        if item_kind == "auto":
            duplicate_pairs = await run_in_threadpool(exact_duplicate_pairs, paths)
            duplicate_basis = "exact_bytes"
            if not duplicate_pairs and _is_authorized_tester(request):
                from routes.recovered_live_inspection import staging_enabled
                if staging_enabled():
                    duplicate_pairs = await run_in_threadpool(near_identical_jpeg_pairs, paths)
                    duplicate_basis = "near_identical_jpeg"
            if duplicate_pairs:
                if retry:
                    raise HTTPException(status_code=422, detail="Repeated correction photographs. Replace them before retrying.")
                warning = ("These photos appear nearly identical. Replace them with different views of the same physical board. Your daily analysis has not been used."
                           if duplicate_basis == "near_identical_jpeg" else
                           "Replace repeated photos with different views of the same physical board. Your daily analysis has not been used.")
                return {
                    "status": "success",
                    "mode": "multi_photo_identity_blocked",
                    "credit_consumed": False,
                    "photo_count": len(paths),
                    "views": [],
                    "case_warning": warning,
                    "photo_overlap_diagnostics": {
                        "status": "duplicate_uploads_detected",
                        "duplicate_photo_basis": duplicate_basis,
                        "duplicate_photo_pairs": duplicate_pairs,
                        "pairs": [],
                        "independent_physical_identity_verified": False,
                    },
                    "combined": {
                        "status": "case_identity_failed",
                        "board_type": "Duplicate photos require replacement",
                        "grade": "UNRESOLVED",
                        "confidence": 0,
                        "score": 0,
                        "recommendation": warning,
                        "same_board_verification": {
                            "status": "DUPLICATE_PHOTOS_IN_CASE",
                            "same_board": None,
                            "block_reconciliation": True,
                            "duplicate_photo_pairs": duplicate_pairs,
                            "identity_next_step": warning,
                        },
                    },
                }
        if review:
            visitor = usage_gate._visitor_id(request)
            try:
                view_digests = await run_in_threadpool(correction_rpc.bind_views, paths)
                if retry:
                    day = usage_gate._utc_day()
                    redeemed = await run_in_threadpool(correction_rpc.redeem, visitor=visitor,
                                                       receipt=correction_receipt, submitted=view_digests)
                    if not redeemed or usage_gate._utc_day() != day:
                        raise HTTPException(status_code=403, detail="Correction expired, used, or does not match this case.")
                    usage = usage_gate.GateDecision(True, visitor, 1, 1, 0, day, "correction_redeemed")
                else:
                    usage, claim_id = await run_in_threadpool(correction_rpc.reserve, visitor)
                    if not usage.allowed:
                        return JSONResponse(status_code=429, content=free_gate_payload(usage))
            except (correction_rpc.CorrectionUnavailable, OSError):
                raise HTTPException(status_code=503, detail="Correction accounting unavailable. No analysis started.") from None
        else:
            usage, blocked = await run_in_threadpool(_claim_or_block, request, "multi_photo_one_board")
            if blocked is not None:
                return blocked
        for i, (upload, path) in enumerate(zip(files, paths), 1):
            if item_kind == "processor":
                from routes.processor_case import inspect_processor
                result = inspect_processor(str(path))
            else:
                # Two-photo cases can be CPU-intensive; keep API health responsive.
                result = await run_in_threadpool(analyze_board, str(path))
            result["board"] = upload.filename
            result["view_number"] = i
            result["spike_evidence"] = ({"identity_basis": "USER_SELECTED_COMPONENT", "whole_board_valuation": False} if item_kind == "processor" else build_evidence_packet(result))
            results.append(result)
        # Diagnostic only: visual landmark overlap is not verified physical
        # identity. Keep the validated temporary images scoped to this block.
        photo_overlap = (await run_in_threadpool(examine_photo_overlap, paths)
                         if item_kind != "processor" else None)
        if photo_overlap:
            # The core identity gate, not just the staging UI, must block
            # repeated upload bytes even if operator confirmation is checked.
            duplicates = photo_overlap.get("duplicate_photo_pairs") or []
            if duplicates:
                for result in results:
                    result["photo_integrity"] = {"exact_duplicate_pairs": duplicates}
        if reference_inspection and item_kind == "auto":
            from routes.recovered_live_inspection import inspect_case
            reference_review = await run_in_threadpool(inspect_case, paths)
            for result, evidence in zip(results, reference_review.get("views", [])):
                result["reference_review"] = evidence
    if item_kind == "processor":
        from routes.processor_case import processor_case
        return _attach_usage({"status": "success", "mode": "component_inspection", "photo_count": len(results), "views": results, "combined": processor_case(results)}, usage)
    combined = reconcile_case(results, operator_same_board_confirmation=operator_same_board_confirmation)
    if combined.get("status") == "case_identity_failed" or (combined.get("same_board_verification") or {}).get("block_reconciliation"):
        identity = combined.get("same_board_verification") or {}
        multiple = str(identity.get("status", "")).startswith("MULTIPLE_BOARDS")
        payload = {
            "status": "success",
            "mode": "multi_photo_identity_blocked",
            "photo_overlap_diagnostics": photo_overlap,
            "reference_inspection": reference_review,
            "photo_count": len(results),
            "views": results,
            "combined": combined,
            "case_warning": ("Multiple boards detected. Start a separate case for each physical board."
                             if multiple else "Board identity needs clarification. Add clearer views of one board."),
        }
        if retry:
            payload["correction"] = {"status": "used"}
        elif review and claim_id and combined.get("status") == "case_identity_failed":
            try:
                offer = await run_in_threadpool(correction_rpc.issue, claim_id=claim_id,
                    visitor=usage.visitor_id, identity=identity, view_digests=view_digests,
                    view_modes=[(view.get("object_gate") or {}).get("mode") for view in results])
            except correction_rpc.CorrectionUnavailable:
                offer = None
            if offer:
                payload["correction"] = {"status": "available", **offer}
        return _attach_usage(payload, usage)
    econ = _economics_payload(
        sell_whole_value=intact_sell_whole_value,
        partial_recovered_value=partial_recovered_value,
        partial_residual_value=partial_residual_value,
        partial_minutes=partial_minutes,
        partial_costs=partial_costs,
        full_recovery_value=full_recovery_value,
        full_minutes=full_minutes,
        full_costs=full_costs,
    )
    condition = combined.get("condition_and_harvest") or {}
    factor = condition.get("remaining_value_factor", 1.0)
    if current_sell_whole_value is not None:
        econ["sell_whole_value"] = current_sell_whole_value
        factor = 1.0
        sell_basis = "CURRENT CONDITION OFFER"
    elif intact_sell_whole_value is not None:
        sell_basis = "INTACT BOARD BASELINE"
    else:
        sell_basis = "NOT PROVIDED"
    if combined.get("requires_manual_board_verification"):
        # Inputs may be collected, but an unresolved PCB-like face must never
        # produce a sell/strip/recover winner in an automated combined case.
        combined["recovery_economics"] = {
            "status": "board_verification_required", "winner": None,
            "needs_values": True,
            "sell_value_basis": sell_basis,
            "message": "No economics recommendation until the PCB-like view and buyer category are verified.",
        }
    else:
        combined["recovery_economics"] = compare_paths(condition_factor=factor, **econ)
        combined["recovery_economics"]["sell_value_basis"] = sell_basis
    combined["recovery_economics"]["condition_link"] = {
        "condition": condition.get("condition"),
        "remaining_value_factor": condition.get("remaining_value_factor", 1.0),
        "rule": "Current-condition offers are never discounted twice. Intact-board baselines may be reduced only by confirmed harvesting. Uncertain absence creates no deduction.",
    }
    combined["spike_evidence"] = build_evidence_packet(combined, condition_observations=condition.get("observations"))
    payload = {
        "status": "success",
        "mode": "same_board_multi_photo",
        "photo_overlap_diagnostics": photo_overlap,
        "photo_count": len(results),
        "views": results,
        "combined": combined,
    }
    if retry:
        payload["correction"] = {"status": "used"}
    return _attach_usage(payload, usage)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080)


