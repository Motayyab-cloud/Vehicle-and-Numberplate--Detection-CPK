"""RunManager: starts / stops LiveRunners and keeps their state for the API.

One run = one source (camera / stream / file) + its own Pipeline (tracker, votes) on the
shared models + one LiveRunner thread. Results go to the db-writer queue; the API only
reads each runner's latest Snapshot.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

from kst import config, device
from kst.live import LiveRunner
from kst.pipeline import Pipeline
from kst.stream import FileCapture, LiveCapture

from . import uploads
from .db_writer import DbWriter
from .models import ModelRegistry

log = logging.getLogger("kst.runs")

LIVE_TYPES = {"streamer", "rtsp", "webcam"}
FILE_TYPES = {"upload", "demo"}
CAMERA_IDS = {"rtsp": "KHI-RTSP-01", "upload": "KHI-UPLOAD-01", "demo": "KHI-DEMO-01"}
KEEP_FINISHED = 20


class RunConflict(RuntimeError):
    pass


class RunNotFound(KeyError):
    pass


def redact_url(url: str) -> str:
    """rtsp://user:pass@host/path -> rtsp://user@host/path (never store passwords)."""
    try:
        u = urlsplit(url)
    except ValueError:
        return url
    if u.password is None:
        return url
    host = u.hostname or ""
    if u.port:
        host += f":{u.port}"
    netloc = f"{u.username}@{host}" if u.username else host
    return urlunsplit((u.scheme, netloc, u.path, u.query, u.fragment))


@dataclass
class Run:
    id: str                                  # uuid hex (= runs.id, = pipeline.run_id)
    camera_id: str
    source_type: str
    source_ref: str                          # display / DB value (no password)
    runner: LiveRunner
    settings: dict
    started_at: datetime
    summary: dict | None = None
    _key: tuple = field(default=(), repr=False)

    @property
    def source(self):
        return self.runner.source

    def status(self) -> str:
        r, src = self.runner, self.runner.source
        if r.finished:
            return "error" if (r.error or getattr(src, "error", None)) else "finished"
        if getattr(src, "reconnecting", False) or getattr(src, "stale", False):
            return "reconnecting"
        if getattr(src, "connecting", False) or r.snapshot().frame_no == 0:
            return "connecting"
        return "running"

    def error_text(self) -> str | None:
        return self.runner.error or getattr(self.source, "error", None)


class RunManager:
    def __init__(self, models: ModelRegistry, writer: DbWriter):
        self.models, self.writer = models, writer
        self._runs: "OrderedDict[str, Run]" = OrderedDict()
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- queries
    def get(self, run_id: str) -> Run:
        run = self._runs.get(run_id.replace("-", ""))
        if run is None:
            raise RunNotFound(run_id)
        return run

    def list(self) -> list[Run]:
        return list(reversed(self._runs.values()))

    def active(self) -> list[Run]:
        return [r for r in self._runs.values() if not r.runner.finished]

    # ---------------------------------------------------------------- start / stop
    def start(self, source_type: str, ref: str | None, rtsp_url: str | None,
              vehicle_conf: float, plate_conf: float, skip: int | None) -> Run:
        """Blocking (model wait, opening a file): call from a worker thread.
        `rtsp_url` is the resolved URL for streamer / rtsp sources."""
        key = (source_type, str(ref))
        with self._lock:
            for r in self.active():
                if r._key == key:
                    raise RunConflict(f"A run is already active for this source ({r.camera_id}).")
        self.models.wait()

        default_skip = config.DEFAULT_SKIP_FRAMES_GPU if device.USE_CUDA else \
            config.DEFAULT_SKIP_FRAMES
        skip = default_skip if skip is None else skip
        if source_type == "webcam":
            index = int(ref or 0)
            src, cam_id, shown = LiveCapture(index), f"CAM-{index}", str(index)
        elif source_type in ("rtsp", "streamer"):
            if not rtsp_url:
                raise ValueError("No stream URL")
            src = LiveCapture(rtsp_url)
            shown = ref if source_type == "streamer" else redact_url(rtsp_url)
            cam_id = CAMERA_IDS["rtsp"] if source_type == "rtsp" else \
                f"KHI-STREAM-{str(ref).upper()}"
        elif source_type == "upload":
            path, meta = uploads.get(str(ref))
            src, cam_id, shown = FileCapture(str(path), skip), CAMERA_IDS["upload"], \
                meta["filename"]
        elif source_type == "demo":
            src, cam_id, shown = FileCapture(str(uploads.demo_path()), skip), \
                CAMERA_IDS["demo"], "demo video"
        else:
            raise ValueError(f"Unknown source type '{source_type}'")
        if source_type in FILE_TYPES and not src.isOpened():
            src.release()
            raise ValueError("Could not open the video file.")

        run_id = uuid.uuid4().hex
        settings = {"vehicle_conf": vehicle_conf, "plate_conf": plate_conf,
                    "skip": skip if source_type in FILE_TYPES else None,
                    "zone": list(config.READING_ZONE)}
        started = datetime.now(timezone.utc)
        self.writer.put_run({
            "id": uuid.UUID(run_id), "camera_id": cam_id, "source_type": source_type,
            "source_ref": shown, "started_at": started, "device": self.models.device_label(),
            "settings": settings})
        pipeline = Pipeline(self.models.detector, self.models.analyzer,
                            sink=self.writer.put_sighting, camera_id=cam_id,
                            two_wheeler_detector=self.models.two_wheeler, run_id=run_id)
        runner = LiveRunner(src, pipeline, vehicle_conf, plate_conf, on_done=self._on_done)
        run = Run(run_id, cam_id, source_type, shown, runner, settings, started, _key=key)
        with self._lock:
            self._runs[run_id] = run
            self._trim()
        runner.start()
        log.info("run %s started: %s %s", run_id[:8], source_type, shown)
        return run

    def update(self, run_id: str, vehicle_conf: float | None, plate_conf: float | None) -> Run:
        run = self.get(run_id)
        if vehicle_conf is not None:
            run.runner.vehicle_conf = run.settings["vehicle_conf"] = vehicle_conf
        if plate_conf is not None:
            run.runner.plate_conf = run.settings["plate_conf"] = plate_conf
        return run

    def stop(self, run_id: str) -> Run:
        """Blocking: waits for the runner to finish its current frame."""
        run = self.get(run_id)
        run.runner.stop()
        deadline = time.monotonic() + 5
        while run.summary is None and time.monotonic() < deadline:   # set by _on_done
            time.sleep(0.02)
        return run

    def stop_all(self) -> None:
        for run in self.active():
            run.runner.stop(timeout=5)

    # ---------------------------------------------------------------- internals
    def _on_done(self, runner: LiveRunner) -> None:
        run = self._runs.get(runner.pipeline.run_id)
        snap = runner.snapshot()
        reason = runner.done_reason
        if run is not None:
            run.summary = {
                "reason": reason, "camera_id": run.camera_id, "counts": snap.counts,
                "type_counts": snap.type_counts, "tracks": snap.tracks,
                "zone_vehicles": snap.zone_vehicles, "read_in_zone": snap.read_in_zone,
                "frames": snap.frame_no, "rows": snap.rows, "error": run.error_text(),
            }
        self.writer.put_run_end(runner.pipeline.run_id, reason,
                                datetime.fromtimestamp(runner.ended_at or time.time(),
                                                       timezone.utc))
        log.info("run %s ended: %s", runner.pipeline.run_id[:8], reason)

    def _trim(self) -> None:
        finished = [k for k, r in self._runs.items() if r.runner.finished]
        for k in finished[:max(0, len(finished) - KEEP_FINISHED)]:
            del self._runs[k]
