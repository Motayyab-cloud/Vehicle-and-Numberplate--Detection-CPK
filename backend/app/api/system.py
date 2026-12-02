from __future__ import annotations

from fastapi import APIRouter
from starlette.concurrency import run_in_threadpool

from kst import config, device
from kst.appearance import COLOR_NAMES

from .. import state
from ..db.engine import db_up
from ..schemas import HealthOut, ModelInfo, SystemOut
from ..services import streamer_client

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health", response_model=HealthOut)
async def health() -> HealthOut:
    db = await run_in_threadpool(db_up)
    if not streamer_client.configured():
        streamer = "not_configured"
    else:
        try:
            await streamer_client.list_streams(timeout=1.5)
            streamer = "up"
        except streamer_client.StreamerUnavailable:
            streamer = "down"
    m = state.models
    ok = db and m.ready and streamer != "down"
    return HealthOut(status="ok" if ok else "degraded", db="up" if db else "down",
                     models_loaded=m.ready, models_state=m.state, streamer=streamer,
                     db_writer=state.writer.status())


def _model_rows() -> list[ModelInfo]:
    m = state.models
    rows: list[ModelInfo] = []
    if m.ready:
        det, an = m.detector, m.analyzer
        prov = an.providers()
        rows.append(ModelInfo(
            stage="Vehicle detection", model=det.model_file, status=det.backend, ok=True,
            classes=list(det.names),
            provider=device.TORCH_DEVICE if det.yolo is not None
            else det.session.get_providers()[0]))
        if an.alpr:
            rows.append(ModelInfo(
                stage="Plate detection + OCR",
                model=f"fast-alpr: {config.ALPR_DETECTOR} + {config.ALPR_OCR} (ONNX)",
                status=f"{prov.get('plate detector', '?')} / {prov.get('plate OCR', '?')}",
                ok=True, provider=prov.get("plate detector")))
        else:
            rows.append(ModelInfo(
                stage="Plate detection + OCR", model="fast-alpr", ok=False,
                status=an.errors.get("fast-alpr", "unavailable") + " (falling back to RapidOCR)"))
        rows.append(ModelInfo(
            stage="Plate OCR fallback", model="RapidOCR (PaddleOCR on ONNX) + Pillow cleaning",
            ok=bool(an.plates),
            status=prov.get("RapidOCR", "?") if an.plates else an.errors.get("ocr", "?"),
            provider=prov.get("RapidOCR")))
        if m.two_wheeler:
            tw = "active, adds bikes the main model misses"
        elif not config.USE_TWO_WHEELER_DETECTOR:
            tw = f"off: all vehicles come from {det.model_file}"
        else:
            tw = "unavailable"
        rows.append(ModelInfo(
            stage="Two-wheeler detector",
            model="plateReader.pt (COCO YOLOv8n: bicycle + motorcycle)",
            ok=bool(m.two_wheeler) or not config.USE_TWO_WHEELER_DETECTOR, status=tw))
    rows += [
        ModelInfo(stage="Color", model="Pillow Shades-of-Gray + HSV voting", ok=True,
                  status="heuristic (no colour model delivered)"),
        ModelInfo(stage="Shape", model="Box geometry + vehicle class", ok=True,
                  status="heuristic"),
        ModelInfo(stage="Tracking", model="IoU tracker + per-track majority votes", ok=True,
                  status="ok"),
    ]
    return rows


@router.get("/system", response_model=SystemOut)
def system() -> SystemOut:
    m = state.models
    gpu = device.USE_CUDA
    return SystemOut(
        torch_device=device.TORCH_DEVICE, torch_summary=device.summary(), use_cuda=gpu,
        gpu_name=device.GPU_NAME, gpu_mem_gb=device.GPU_MEM_GB,
        torch_fallback_reason=device.FALLBACK_REASON, onnx_summary=device.ort_summary(),
        onnx_verified=device.ORT_VERIFIED, onnx_fallback_reason=device.ORT_FALLBACK_REASON,
        forced_device=device.FORCE or None, models_state=m.state, models_error=m.error,
        models_load_seconds=m.load_seconds, models=_model_rows(),
        vehicle_types=m.vehicle_types(), color_names=COLOR_NAMES,
        config={
            "vehicle_model": config.VEHICLE_MODEL.name, "detect_imgsz": config.DETECT_IMGSZ,
            "vehicle_conf": config.VEHICLE_CONF, "plate_conf": config.PLATE_CONF,
            "nms_iou": config.NMS_IOU, "reading_zone": list(config.READING_ZONE),
            "max_analyses_per_track": config.MAX_ANALYSES_PER_TRACK,
            "analyses_per_frame": config.ANALYSES_PER_FRAME_GPU if gpu
            else config.ANALYSES_PER_FRAME,
            "default_skip": config.DEFAULT_SKIP_FRAMES_GPU if gpu else config.DEFAULT_SKIP_FRAMES,
            "display_max_width": config.DISPLAY_MAX_WIDTH, "display_fps": config.DISPLAY_FPS,
            "idle_timeout_s": config.LIVE_IDLE_TIMEOUT_S,
            "hw_video_decode": config.HW_VIDEO_DECODE,
            "alpr_detector": config.ALPR_DETECTOR, "alpr_ocr": config.ALPR_OCR,
        })
