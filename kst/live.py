"""Background inference worker for one live run.

Three stages run in parallel, so none waits for another:
  capture thread (stream.LiveCapture / FileCapture) -> newest decoded frame
  LiveRunner thread (this file)                     -> detection + tracking + plates, overlay, JPEG
  web clients (backend: MJPEG / WebSocket)          -> only read the latest published Snapshot

The runner loops back-to-back with no sleeps: as soon as one frame is done it takes the
next, which keeps the GPU busy as long as frames keep arriving. Slow clients never slow it:
they always get the newest Snapshot and skip older ones.
"""
from __future__ import annotations

import threading
import time
import traceback
from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Callable

import cv2
import numpy as np

from . import config
from .overlay import draw_detections
from .pipeline import Pipeline


@dataclass(frozen=True)
class Snapshot:
    jpeg: bytes | None = None             # annotated frame, downscaled + JPEG-encoded
    frame_no: int = 0                     # analysed frames so far (also the JPEG's sequence no.)
    in_frame: int = 0
    zone_vehicles: int = 0
    read_in_zone: int = 0
    tracks: int = 0
    type_counts: dict = field(default_factory=dict)
    counts: dict = field(default_factory=dict)
    rows: list = field(default_factory=list)  # reading-zone rows (copies), each with "version"
    infer_ms: float = 0.0
    fps: float = 0.0                      # analysed frames per second
    receive_fps: float = 0.0              # frames per second arriving from the source
    frame_age_ms: float = 0.0             # age of the analysed frame when inference started
    dropped: int = 0                      # live: decoded frames never analysed (newer one won)
    progress: tuple | None = None         # files: (frame, total)
    status: str = "Starting..."


def _encode(frame: np.ndarray) -> bytes:
    h, w = frame.shape[:2]
    if w > config.DISPLAY_MAX_WIDTH:
        s = config.DISPLAY_MAX_WIDTH / w
        frame = cv2.resize(frame, (config.DISPLAY_MAX_WIDTH, int(h * s)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return buf.tobytes() if ok else b""


class LiveRunner(threading.Thread):
    def __init__(self, source, pipeline: Pipeline, vehicle_conf: float, plate_conf: float,
                 on_done: Callable[["LiveRunner"], None] | None = None,
                 idle_timeout_s: float = config.LIVE_IDLE_TIMEOUT_S):
        super().__init__(daemon=True, name=f"inference-{pipeline.run_id[:8]}")
        self.source, self.pipeline = source, pipeline
        # Clients update these while running (applied on the next frame).
        self.vehicle_conf, self.plate_conf = vehicle_conf, plate_conf
        self.done_reason: str | None = None
        self.error: str | None = None
        self.idle_timeout_s = idle_timeout_s
        self.last_touch = time.monotonic()    # client heartbeat; see idle_timeout_s
        self.started_at = time.time()
        self.ended_at: float | None = None
        self._on_done = on_done
        self._stop_evt = threading.Event()
        self._lock = threading.Lock()
        self._snap = Snapshot()

    # ---------------------------------------------------------------- client side
    def snapshot(self) -> Snapshot:
        with self._lock:
            return self._snap

    def touch(self) -> None:
        """A client is still watching: keeps the run from stopping as idle."""
        self.last_touch = time.monotonic()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop_evt.set()
        if self.is_alive() and self is not threading.current_thread():
            self.join(timeout)

    @property
    def finished(self) -> bool:
        return self.done_reason is not None

    # ---------------------------------------------------------------- worker side
    def run(self) -> None:
        try:
            self._loop()
        except Exception as e:                # surface it in the UI instead of dying silently
            self.error = f"{type(e).__name__}: {e}"
            traceback.print_exc()
            self.done_reason = "Stopped by an error"
        finally:
            self.done_reason = self.done_reason or "Stopped"
            self.ended_at = time.time()
            try:
                self.source.release()
            except Exception:
                traceback.print_exc()
            if self._on_done is not None:
                try:
                    self._on_done(self)
                except Exception:
                    traceback.print_exc()

    def _publish_status(self, status: str) -> None:
        src = self.source
        with self._lock:
            self._snap = replace(self._snap, status=status,
                                 receive_fps=getattr(src, "receive_fps", 0.0),
                                 dropped=getattr(src, "dropped", 0))

    def _loop(self) -> None:
        pl, src = self.pipeline, self.source
        fps = 0.0
        while not self._stop_evt.is_set():
            if time.monotonic() - self.last_touch > self.idle_timeout_s:
                self.done_reason = (f"Stopped: no client watched for "
                                    f"{self.idle_timeout_s:.0f} s")
                return
            frame = src.next_frame(0.5)
            if frame is None:
                if src.ended:
                    # short label; the detailed reason is src.error
                    self.done_reason = "Video finished" if src.is_file else \
                        "Camera signal lost" if getattr(src, "connected", True) else \
                        "Could not connect to the camera"
                    return
                self._publish_status(src.status)  # still connected, no new frame yet
                continue
            age = getattr(src, "frame_age_ms", 0.0)
            t0 = time.perf_counter()
            dets = pl.process(frame, self.vehicle_conf, self.plate_conf)
            infer = time.perf_counter() - t0
            jpeg = _encode(draw_detections(frame, dets, pl.zone, pl.counts))
            total = time.perf_counter() - t0
            fps = 1 / total if fps == 0 else 0.9 * fps + 0.1 / total
            rows = pl.seen_rows()
            snap = Snapshot(
                jpeg=jpeg, frame_no=pl.frame_no, in_frame=len(dets), zone_vehicles=len(pl.seen),
                read_in_zone=sum(pl.counts.values()), tracks=pl.tracker.next_id - 1,
                type_counts=dict(Counter(r["type"] for r in rows).most_common()),
                counts=dict(pl.counts), rows=rows, infer_ms=infer * 1000, fps=fps,
                receive_fps=getattr(src, "receive_fps", 0.0), frame_age_ms=age,
                dropped=getattr(src, "dropped", 0), progress=src.progress(), status="Running")
            with self._lock:
                self._snap = snap
        self.done_reason = self.done_reason or "Stopped by operator"
