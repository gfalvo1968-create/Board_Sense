from routes.paid_access_preview import router as paid_access_preview_router
from fastapi import FastAPI, UploadFile, File, Form, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path
from typing import List, Optional
import uvicorn
import shutil
from ecosystem import get_ecosystem
from routes.board_analyzer import analyze_board
from routes.pair_reasoner import reconcile_pair
from routes.pair_decision_guard import guard_pair
from routes.spike_evidence_packet import build_evidence_packet
from routes.case_reasoner import reconcile_case
from routes.inspection_target import parse_inspection_target, apply_inspection_target
from routes.free_usage_gate import check_free_board_allowance, record_free_board_use, free_gate_payload
from recovery_lab.core.time_value import compare_paths
from routes.grade import router as grade_router
from routes.irm_core import router as irm_router
from routes.market_bridge import router as market_router
from routes.reference_loader import load_reference_data
from routes.upload_security import UploadBodyLimitMiddleware, PrivateResponseNoStoreMiddleware, validated_board_images
from routes.origin_security import OriginProtectionMiddleware
from routes.case_recovery_route import router as recovery_router
from routes.recovered_library_status import router as recovered_library_router

app = FastAPI(title="Board Sense")
app.add_middleware(UploadBodyLimitMiddleware)
app.add_middleware(OriginProtectionMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://gfalvo1968-create.github.io", "https://boardsense.scrapradarfamily.com", "https://scrap-radar-family-phase7c-test.vercel.app", "https://scrap-radar-family-phase7c-git-c1888f-gfalvo1968-1124s-projects.vercel.app"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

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
# Generated blueprints are delivered inline; never mount their storage publicly.
# Do not expose generated customer crop files through public static routes.
app.include_router(grade_router)
app.include_router(irm_router)
app.include_router(market_router)
app.include_router(recovery_router)
app.include_router(recovered_library_router)
app.include_router(paid_access_preview_router)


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


@app.post("/analyze")
async def analyze_board_route(request: Request, file: UploadFile = File(...), inspection_target: Optional[str] = Form(None)):
    blocked = _gate_or_block(request)
    if blocked:
        return blocked
    with validated_board_images([file], IMAGE_DIR) as paths:
        usage, blocked = _claim_or_block(request, "single_board")
        if blocked is not None:
            return blocked
        file_path = paths[0]
        result = analyze_board(str(file_path))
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


@app.post("/pilot/paid/analyze-case", include_in_schema=False)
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
    case_id: Optional[str] = Form(None),
    reference_inspection: bool = Form(False),
):
    """Analyze 2-6 photos of one physical board and consume one daily free-board allowance."""
    import os
    from contextlib import ExitStack
    from routes import free_usage_gate as gate
    from routes.case_binding import case_fingerprint
    from routes.case_lifecycle import CaseLifecycle, CaseDenied
    from routes.case_reservation_client import ReservationUnavailable
    from routes import case_report_recovery_client as recovery
    from routes.case_report_recovery import RecoveryCodecError, receipt_hash
    from routes import paid_case_lifecycle as paid
    from routes.paid_report_recovery import PaidReportSession
    paid_pilot = request.url.path == "/pilot/paid/analyze-case"
    paid_intent = paid_request_id = paid_receipt = None
    if paid_pilot:
        paid_intent, paid_request_id, paid_receipt = paid_pilot_headers(request)
        if item_kind != "auto" or reference_inspection:
            raise HTTPException(422, "Only automatic board cases are supported in this pilot")
        if operator_same_board_confirmation != bool(case_id):
            raise HTTPException(400, "Confirmation requires the previous case ID")
        if case_id and case_id != paid_request_id:
            raise HTTPException(400, "Case identifiers do not match")
    if reference_inspection:
        from routes.reference_inspection_gate import rejection_status
        rejection = rejection_status(request)
        if rejection:
            return JSONResponse(status_code=rejection, content={
                "status": "reference_inspection_unavailable", "allowance_consumed": False})
        if item_kind != "auto":
            return JSONResponse(status_code=422, content={
                "status": "reference_inspection_requires_board", "allowance_consumed": False})
    reservation_enabled = (os.getenv("BOARD_SENSE_CASE_RESERVATIONS") == "1"
                           and item_kind == "auto" and not gate._is_authorized_tester(request))
    if paid_pilot:
        reservation_enabled = False
    if not reservation_enabled and not paid_pilot:
        blocked = _gate_or_block(request)
        if blocked:
            return blocked
    if item_kind not in ("auto", "processor"):
        raise HTTPException(status_code=422, detail="Choose automatic board analysis or loose processor inspection.")
    if len(files) < 2 or len(files) > 6:
        return {"status": "error", "message": "Choose between 2 and 6 photos of the same board."}
    recovery_session = None
    recovery_required = reservation_enabled and recovery.enabled()
    if recovery_required:
        receipts = request.headers.getlist("x-board-sense-recovery-receipt")
        try:
            if len(receipts) != 1:
                raise RecoveryCodecError("Invalid receipt")
            receipt_hash(receipts[0])
        except RecoveryCodecError:
            return JSONResponse(status_code=400, content={
                "status": "invalid_recovery_receipt",
                "message": "A valid recovery receipt is required for this case.",
                "allowance_consumed": False,
            })
    try:
        with ExitStack() as stack:
            results = []
            reference_review = None
            with validated_board_images(files, IMAGE_DIR) as paths:
                if item_kind == "auto":
                    from routes.free_usage_gate import _is_authorized_tester
                    from routes.photo_overlap_diagnostics import exact_duplicate_pairs, near_identical_jpeg_pairs
                    if paid_pilot or reservation_enabled or _is_authorized_tester(request):
                        exact = exact_duplicate_pairs(paths)
                        visual = near_identical_jpeg_pairs(paths)
                        duplicates = sorted({tuple(pair) for pair in exact + visual})
                        if duplicates:
                            return JSONResponse(status_code=422, content={
                                "status": "duplicate_photos",
                                "message": "Repeated or visually near-identical photos detected. Replace the later view with a distinct photograph.",
                                "duplicate_photo_pairs": [list(pair) for pair in duplicates],
                                "replace_views": sorted({pair[1] for pair in duplicates}),
                                "allowance_consumed": False,
                            })
                lifecycle = None
                if paid_pilot:
                    from routes.case_binding import case_fingerprint
                    fingerprint = case_fingerprint(paths)
                    recovery_session = PaidReportSession(
                        request, paid_intent, paid_request_id, fingerprint, paid_receipt)
                    lifecycle = stack.enter_context(paid.PaidCaseReview(
                        request, paid_intent, fingerprint, case_id=case_id,
                        confirmed=operator_same_board_confirmation,
                        new_case_id=None if case_id else paid_request_id))
                elif reservation_enabled:
                    if recovery_required:
                        recovery_session = recovery.RecoverySession(request, receipts[0])
                        recovery_session.require_ready()
                    lifecycle = stack.enter_context(CaseLifecycle(request, case_fingerprint(paths),
                        case_id=case_id, confirmed=operator_same_board_confirmation,
                        attempt_limit=max(3, gate.DAILY_FREE_BOARD_LIMIT)))
                else:
                    usage, blocked = _claim_or_block(request, "multi_photo_one_board")
                    if blocked is not None:
                        return blocked
                for i, (upload, path) in enumerate(zip(files, paths), 1):
                    if item_kind == "processor":
                        from routes.processor_case import inspect_processor
                        result = inspect_processor(str(path))
                    else:
                        result = analyze_board(str(path))
                    result["board"] = upload.filename
                    result["view_number"] = i
                    result["spike_evidence"] = ({"identity_basis": "USER_SELECTED_COMPONENT", "whole_board_valuation": False} if item_kind == "processor" else build_evidence_packet(result))
                    results.append(result)
                overlap = None
                if item_kind == "auto":
                    from routes.free_usage_gate import _is_authorized_tester
                    if _is_authorized_tester(request):
                        try:
                            from routes.photo_overlap_diagnostics import examine_photo_overlap
                            overlap = examine_photo_overlap(paths)
                        except Exception:
                            # Optional inspection must not alter the existing identity gate.
                            overlap = {"status": "unavailable", "pairs": [],
                                       "independent_physical_identity_verified": False}
                if reference_inspection:
                    combined = reconcile_case(results, operator_same_board_confirmation=operator_same_board_confirmation)
                    # Only an already accepted case can use reference inspection.
                    # Never pass reference output into reconciliation or economics.
                    if (reference_inspection and combined.get("status") != "case_identity_failed"
                            and not (combined.get("same_board_verification") or {}).get("block_reconciliation")):
                        from routes.reference_inspection_gate import unavailable_evidence
                        try:
                            from starlette.concurrency import run_in_threadpool
                            from routes.recovered_live_inspection import inspect_case
                            reference_review = await run_in_threadpool(inspect_case, paths)
                        except Exception:
                            reference_review = unavailable_evidence()
            if item_kind == "processor":
                from routes.processor_case import processor_case
                return _attach_usage({"status": "success", "mode": "component_inspection", "photo_count": len(results), "views": results, "combined": processor_case(results)}, usage)
            if not reference_inspection:
                combined = reconcile_case(results, operator_same_board_confirmation=operator_same_board_confirmation)
            if overlap is not None:
                combined["photo_overlap_diagnostics"] = overlap
            if combined.get("status") == "case_identity_failed" or (combined.get("same_board_verification") or {}).get("block_reconciliation"):
                identity = combined.get("same_board_verification") or {}
                multiple = str(identity.get("status", "")).startswith("MULTIPLE_BOARDS")
                if lifecycle is not None:
                    pending_id = None if multiple or operator_same_board_confirmation else lifecycle.pause()
                    return {"status": "success", "mode": "multi_photo_identity_blocked",
                            "photo_count": len(results), "views": [],
                            "combined": {"same_board_verification": {"status": identity.get("status"), "block_reconciliation": True}},
                            "case_id": pending_id, "allowance_consumed": False,
                            "case_warning": "Start a new case." if pending_id is None else "Confirm the same physical board and resubmit the same photographs."}
                return _attach_usage({
                    "status": "success",
                    "mode": "multi_photo_identity_blocked",
                    "photo_count": len(results),
                    "views": results,
                    "combined": combined,
                    "case_warning": ("Multiple boards detected. Start a separate case for each physical board."
                                     if multiple else "Board identity needs clarification. Add clearer views of one board."),
                }, usage)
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
                "photo_count": len(results),
                "views": results,
                "combined": combined,
            }
            # Explicit tester-only evidence; not part of public protected recovery.
            if reference_inspection and reference_review is not None:
                payload["reference_inspection"] = reference_review
            if lifecycle is not None:
                if recovery_session is not None:
                    return lifecycle.complete_with_recovery(recovery_session, payload)
                lifecycle.complete()
                payload["allowance_consumed"] = True
                return payload
            return _attach_usage(payload, usage)
    except paid.PaidCaseDenied:
        return JSONResponse(status_code=403, content={"status": "paid_case_denied", "allowance_consumed": False})
    except paid.PaidCaseUnavailable:
        return JSONResponse(status_code=503, content={"status": "paid_case_unavailable"})
    except (ReservationUnavailable, RecoveryCodecError):
        return JSONResponse(status_code=503, content={"status": "temporarily_unavailable", "message": "Case service temporarily unavailable."})
    except (CaseDenied, ValueError) as exc:
        if not reservation_enabled:
            raise
        return JSONResponse(status_code=409, content={"status": "case_unavailable", "message": "Case could not continue. Start a new case or try again later."})


def paid_pilot_headers(request: Request):
    """Require an explicitly isolated staging environment and bound request identifiers."""
    import os
    import re
    from uuid import UUID
    if (os.getenv("BOARD_SENSE_ENV", "").lower() != "staging" or
        os.getenv("RAILWAY_ENVIRONMENT_NAME", "").lower() != "staging" or
        any(os.getenv(flag) != "1" for flag in (
            "BOARD_SENSE_PAID_REVIEW", "BOARD_SENSE_PAID_LIFECYCLE_PILOT",
            "BOARD_SENSE_PAID_RECOVERY_PILOT"))):
        raise HTTPException(404, "Not found")
    def single(name):
        values = request.headers.getlist(name)
        if len(values) != 1:
            raise HTTPException(400, "Missing or repeated pilot header")
        return values[0]
    auth = single("authorization")
    if (not auth.startswith("Bearer ") or not 20 <= len(auth[7:]) <= 8192
        or any(c.isspace() for c in auth[7:])):
        raise HTTPException(401, "Sign in to your customer account")
    intent = single("x-board-sense-paid-intent")
    request_id = single("x-board-sense-paid-request-id")
    receipt = single("x-board-sense-recovery-receipt")
    try:
        if str(UUID(intent)) != intent or str(UUID(request_id)) != request_id:
            raise ValueError()
    except ValueError:
        raise HTTPException(400, "Invalid pilot identifier") from None
    if not re.fullmatch(r"[0-9a-f]{64}", receipt):
        raise HTTPException(400, "Invalid recovery receipt")
    return intent, request_id, receipt


@app.post("/pilot/paid/recover-case", include_in_schema=False)
async def recover_paid_case(request: Request, files: List[UploadFile] = File(...)):
    """Recover an existing sandbox report without analysis or a new reservation."""
    from routes import paid_case_lifecycle as paid
    from routes.paid_report_recovery import PaidReportSession
    from routes.case_binding import case_fingerprint
    intent, request_id, receipt = paid_pilot_headers(request)
    if not 2 <= len(files) <= 6:
        raise HTTPException(422, "Choose two to six original views")
    try:
        with validated_board_images(files, IMAGE_DIR) as paths:
            fingerprint = case_fingerprint(paths)
        return PaidReportSession(request, intent, request_id, fingerprint, receipt).recover()
    except paid.PaidCaseDenied:
        raise HTTPException(404, "Report unavailable") from None
    except (paid.PaidCaseUnavailable, ValueError):
        raise HTTPException(503, "Report temporarily unavailable") from None


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080)



