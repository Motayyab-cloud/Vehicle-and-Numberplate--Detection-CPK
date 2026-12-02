"""Single-photo check. Like the old Photo tab, results are saved as sightings (camera
KHI-PHOTO, one runs row per photo); pass save=false to only look."""
from __future__ import annotations

import io
import threading
import uuid
from collections import OrderedDict
from datetime import datetime, timezone

import cv2
import numpy as np
from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import Response
from PIL import Image, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

from kst import config
from kst.overlay import draw_detections
from kst.pipeline import Pipeline

from .. import state
from ..schemas import PhotoDetection, PhotoOut
from .errors import api_error

router = APIRouter(prefix="/api/photo", tags=["photo"])

_MAX_KEPT = 30                       # annotated results kept in memory for the image URL
_annotated: "OrderedDict[str, bytes]" = OrderedDict()
_lock = threading.Lock()
MAX_IMAGE_BYTES = 40 << 20


def _analyse(data: bytes, vehicle_conf: float, plate_conf: float, save: bool) -> PhotoOut:
    try:
        img = Image.open(io.BytesIO(data))
        img = img.convert("RGB")
    except (UnidentifiedImageError, OSError):
        raise ValueError("This file is not an image the server can read.")
    frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    state.models.wait()

    run_id = uuid.uuid4().hex
    sink = None
    if save:
        state.writer.put_run({
            "id": uuid.UUID(run_id), "camera_id": "KHI-PHOTO", "source_type": "photo",
            "source_ref": "photo", "started_at": datetime.now(timezone.utc),
            "device": state.models.device_label(),
            "settings": {"vehicle_conf": vehicle_conf, "plate_conf": plate_conf}})
        sink = state.writer.put_sighting
    pipe = Pipeline(state.models.detector, state.models.analyzer, sink=sink,
                    camera_id="KHI-PHOTO", two_wheeler_detector=state.models.two_wheeler,
                    run_id=run_id)
    dets = pipe.process_photo(frame, vehicle_conf, plate_conf)
    fallback = not dets
    if fallback:      # close-up photo the detector misses: analyse the whole image
        dets = [pipe.analyze_whole_image(frame, plate_conf)]
    if save:
        state.writer.put_run_end(run_id, "photo analysed")

    ok, buf = cv2.imencode(".jpg", draw_detections(frame, dets), [cv2.IMWRITE_JPEG_QUALITY, 88])
    photo_id = run_id[:16]
    with _lock:
        _annotated[photo_id] = buf.tobytes() if ok else b""
        while len(_annotated) > _MAX_KEPT:
            _annotated.popitem(last=False)

    def f(v):
        return None if v is None else round(float(v), 3)

    out = [PhotoDetection(
        id=d.track_id, box=[int(v) for v in d.box], type=d.class_name,
        conf=round(float(d.confidence), 3), plate=d.info.get("plate_text"),
        plate_conf=f(d.info.get("plate_conf")), color=d.info.get("color"),
        color_conf=f(d.info.get("color_conf")), shape=d.info.get("shape"),
        plate_source=d.info.get("plate_src")) for d in dets]
    h, w = frame.shape[:2]
    return PhotoOut(photo_id=photo_id, detections=out, whole_image_fallback=fallback,
                    annotated_jpeg_url=f"/api/photo/{photo_id}.jpg", width=w, height=h,
                    saved=save)


@router.post("", response_model=PhotoOut)
async def analyse_photo(file: UploadFile = File(...),
                        vehicle_conf: float = Form(config.VEHICLE_CONF, ge=0.01, le=0.99),
                        plate_conf: float = Form(config.PLATE_CONF, ge=0.01, le=0.99),
                        save: bool = Form(True)) -> PhotoOut:
    data = await file.read(MAX_IMAGE_BYTES + 1)
    await file.close()
    if len(data) > MAX_IMAGE_BYTES:
        raise api_error(413, "Image is larger than 40 MB")
    try:
        return await run_in_threadpool(_analyse, data, vehicle_conf, plate_conf, save)
    except ValueError as e:
        raise api_error(422, str(e))


@router.get("/{photo_id}.jpg", responses={200: {"content": {"image/jpeg": {}}}})
def annotated(photo_id: str) -> Response:
    with _lock:
        jpeg = _annotated.get(photo_id)
    if not jpeg:
        raise api_error(404, "Annotated photo expired; analyse it again")
    return Response(jpeg, media_type="image/jpeg")
