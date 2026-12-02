"""Live runs: REST control, MJPEG video, WebSocket stats + reading-zone rows.

The event loop never runs a model and never waits on a runner: it only reads the latest
Snapshot. Starting / stopping (which may wait for models or a frame) runs in the thread pool.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response, StreamingResponse
from starlette.concurrency import run_in_threadpool

from kst import config

from .. import state
from ..schemas import (RunCreate, RunCreated, RunOut, RunPatch, RunStats, RunSummary,
                       WsFinished, WsStats, WsZoneRows, ZoneRow)
from ..services import streamer_client, uploads
from ..services.runs import Run, RunNotFound
from .errors import api_error

router = APIRouter(prefix="/api/runs", tags=["runs"])

MJPEG_BOUNDARY = "kstframe"
WS_INTERVAL_S = 0.2                      # ~5 messages / s


# ---------------------------------------------------------------- serialisation
def stats_of(run: Run) -> RunStats:
    snap = run.runner.snapshot()
    status = run.status()
    text = snap.status
    if status == "reconnecting":
        text = run.source.status
    elif status == "running":
        text = "Running"
    elif status in ("finished", "error"):
        text = run.runner.done_reason or text
    return RunStats(
        status=status, status_text=text, frame_no=snap.frame_no, fps=round(snap.fps, 2),
        infer_ms=round(snap.infer_ms, 1), receive_fps=round(snap.receive_fps, 2),
        frame_age_ms=round(snap.frame_age_ms, 1), dropped=snap.dropped, in_frame=snap.in_frame,
        zone_vehicles=snap.zone_vehicles, read_in_zone=snap.read_in_zone, tracks=snap.tracks,
        counts=snap.counts, type_counts=snap.type_counts,
        progress=list(snap.progress) if snap.progress else None)


def run_out(run: Run) -> RunOut:
    ended = run.runner.ended_at
    return RunOut(
        id=run.id, camera_id=run.camera_id, source_type=run.source_type,
        source_ref=run.source_ref, status=run.status(), error=run.error_text(),
        started_at=run.started_at,
        ended_at=datetime.fromtimestamp(ended, timezone.utc) if ended else None,
        device=state.models.device_label(), hw_decode=bool(getattr(run.source, "hw", False)),
        is_file=bool(run.source.is_file), settings=run.settings, stats=stats_of(run),
        summary=RunSummary(**run.summary) if run.summary else None)


# ---------------------------------------------------------------- REST
@router.post("", response_model=RunCreated, status_code=201)
async def start_run(body: RunCreate) -> RunCreated:
    src = body.source
    ref, url = src.ref, None
    if src.type == "rtsp":
        url = (ref or "").strip()
        if urlsplit(url).scheme.lower() not in ("rtsp", "rtsps", "rtmp", "http", "https"):
            raise api_error(422, "Enter a stream URL like rtsp://ip:8554/path")
        ref = url
    elif src.type == "streamer":
        if not ref:
            raise api_error(422, "Choose a Streamer stream")
        try:
            stream = await streamer_client.resolve(ref)
        except KeyError:
            raise api_error(404, f"The Streamer has no stream named '{ref}'")
        url = stream["rtsp_url"]
    elif src.type == "webcam":
        try:
            ref = str(int(ref or 0))
        except ValueError:
            raise api_error(422, "Webcam index must be a number")
    elif src.type == "upload":
        try:
            uploads.get(ref or "")
        except KeyError:
            raise api_error(404, f"Unknown upload '{ref}'")
    elif src.type == "demo":
        if not uploads.demo_available():
            raise api_error(404, f"{config.DEMO_ARCHIVE.name} is missing")
        ref = "demo"
    try:
        run = await run_in_threadpool(state.runs.start, src.type, ref, url, body.vehicle_conf,
                                      body.plate_conf, body.skip)
    except ValueError as e:
        raise api_error(422, str(e))
    return RunCreated(run_id=run.id, camera_id=run.camera_id)


@router.get("", response_model=list[RunOut])
def list_runs() -> list[RunOut]:
    return [run_out(r) for r in state.runs.list()]


@router.get("/{run_id}", response_model=RunOut)
def get_run(run_id: str) -> RunOut:
    run = state.runs.get(run_id)
    run.runner.touch()
    return run_out(run)


@router.patch("/{run_id}", response_model=RunOut)
def patch_run(run_id: str, body: RunPatch) -> RunOut:
    return run_out(state.runs.update(run_id, body.vehicle_conf, body.plate_conf))


@router.delete("/{run_id}", response_model=RunOut)
async def stop_run(run_id: str) -> RunOut:
    run = await run_in_threadpool(state.runs.stop, run_id)
    return run_out(run)


# ---------------------------------------------------------------- video
@router.get("/{run_id}/frame.jpg", responses={200: {"content": {"image/jpeg": {}}}})
def latest_frame(run_id: str) -> Response:
    run = state.runs.get(run_id)
    run.runner.touch()
    jpeg = run.runner.snapshot().jpeg
    if not jpeg:
        raise api_error(404, "No frame analysed yet")
    return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/{run_id}/video.mjpg",
            responses={200: {"content": {f"multipart/x-mixed-replace; boundary={MJPEG_BOUNDARY}": {}}}})
async def mjpeg(run_id: str, request: Request) -> StreamingResponse:
    """Annotated frames as MJPEG: always the newest frame, capped at DISPLAY_FPS. A slow
    client simply skips frames; nothing queues up per client."""
    run = state.runs.get(run_id)
    period = 1 / config.DISPLAY_FPS
    head = f"--{MJPEG_BOUNDARY}\r\nContent-Type: image/jpeg\r\n".encode()

    async def frames():
        last = -1
        while True:
            runner = run.runner
            runner.touch()
            snap = runner.snapshot()
            if snap.jpeg and snap.frame_no != last:
                last = snap.frame_no
                yield head + f"Content-Length: {len(snap.jpeg)}\r\n\r\n".encode() + snap.jpeg \
                    + b"\r\n"
            elif runner.finished:
                return
            if await request.is_disconnected():
                return
            await asyncio.sleep(period)

    return StreamingResponse(
        frames(), media_type=f"multipart/x-mixed-replace; boundary={MJPEG_BOUNDARY}",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------- WebSocket
@router.websocket("/{run_id}/events")
async def events(ws: WebSocket, run_id: str) -> None:
    """Pushes WsStats ~5x/s, WsZoneRows when reading-zone rows change (first message:
    the full table), and WsFinished once the run has ended (then closes)."""
    await ws.accept()
    try:
        run = state.runs.get(run_id)
    except RunNotFound:
        await ws.close(code=4404, reason="unknown run")
        return

    async def drain():                   # notice client disconnects promptly
        try:
            while True:
                await ws.receive_text()
        except (WebSocketDisconnect, RuntimeError):
            pass

    reader = asyncio.create_task(drain())
    try:
        rows = run.runner.snapshot().rows
        await ws.send_text(WsZoneRows(full=True, rows=[ZoneRow(**r) for r in rows])
                           .model_dump_json())
        last_v = max((r["version"] for r in rows), default=-1)
        while not reader.done():
            run.runner.touch()
            if run.runner.finished and run.summary is not None:
                await ws.send_text(WsFinished(status=run.status(),
                                              summary=RunSummary(**run.summary))
                                   .model_dump_json())
                await ws.close()
                return
            snap = run.runner.snapshot()
            stats = stats_of(run)
            await ws.send_text(WsStats(run_id=run.id, **stats.model_dump()).model_dump_json())
            changed = [r for r in snap.rows if r["version"] > last_v]
            if changed:
                last_v = max(r["version"] for r in changed)
                await ws.send_text(WsZoneRows(full=False, rows=[ZoneRow(**r) for r in changed])
                                   .model_dump_json())
            await asyncio.sleep(WS_INTERVAL_S)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        reader.cancel()
