from __future__ import annotations

from fastapi import APIRouter, File, UploadFile
from starlette.concurrency import run_in_threadpool

from kst import config, device

from ..schemas import SourcesOut, StreamerSources, StreamerStream, UploadOut
from ..services import streamer_client, uploads
from ..settings import settings
from .errors import api_error

router = APIRouter(prefix="/api", tags=["sources"])


@router.get("/sources", response_model=SourcesOut)
async def sources() -> SourcesOut:
    if streamer_client.configured():
        try:
            streams = await streamer_client.list_streams()
            streamer = StreamerSources(configured=True, reachable=True,
                                       api_url=settings.streamer_api,
                                       streams=[StreamerStream(**s) for s in streams])
        except streamer_client.StreamerUnavailable as e:
            streamer = StreamerSources(configured=True, reachable=False,
                                       api_url=settings.streamer_api, error=str(e))
    else:
        streamer = StreamerSources(configured=False, reachable=False, api_url=None,
                                   error="Set STREAMER_API in .env to list Laptop S streams")
    return SourcesOut(
        streamer=streamer,
        webcam_indexes=list(range(4)),         # not probed: opening a webcam is slow
        uploads=[UploadOut(**u) for u in uploads.list_uploads()],
        demo_available=uploads.demo_available(),
        default_skip=config.DEFAULT_SKIP_FRAMES_GPU if device.USE_CUDA
        else config.DEFAULT_SKIP_FRAMES,
        default_vehicle_conf=config.VEHICLE_CONF, default_plate_conf=config.PLATE_CONF)


@router.post("/uploads", response_model=UploadOut, status_code=201)
async def upload_video(file: UploadFile = File(...)) -> UploadOut:
    try:
        meta = await run_in_threadpool(uploads.save, file.file, file.filename or "video.mp4",
                                       settings.max_upload_mb << 20)
    except ValueError as e:
        raise api_error(422, str(e))
    finally:
        await file.close()
    return UploadOut(**meta)
