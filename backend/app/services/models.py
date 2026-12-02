"""ModelRegistry: loads every model once per process (they live once in GPU memory).

Loading runs on a background thread started at startup, so the API answers (health,
records, search) while the detector warms up; endpoints that need the models wait for it.

Only one backend process may hold the models: a second Uvicorn worker would load them again
(VRAM) and split the run state. A lock file enforces that; see `acquire_process_lock`.
"""
from __future__ import annotations

import logging
import os
import threading
import time
import traceback
from pathlib import Path

from kst import config, device

log = logging.getLogger("kst.models")


class ModelsNotReady(RuntimeError):
    pass


class ModelRegistry:
    def __init__(self):
        self.state = "idle"                 # idle | loading | ready | error
        self.error: str | None = None
        self.detector = None
        self.analyzer = None
        self.two_wheeler = None
        self.load_seconds: float | None = None
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None

    def start_loading(self) -> None:
        if self._thread is None:
            self.state = "loading"
            self._thread = threading.Thread(target=self._load, daemon=True, name="model-loader")
            self._thread.start()

    def _load(self) -> None:
        t0 = time.perf_counter()
        try:
            from kst.vehicle_analysis import VehicleAnalyzer
            from kst.vehicle_detection import TwoWheelerDetector, VehicleDetector

            log.info("loading vehicle detector %s on %s", config.VEHICLE_MODEL.name,
                     device.summary())
            self.detector = VehicleDetector()
            log.info("loading plate detector + OCR")
            self.analyzer = VehicleAnalyzer()
            if config.USE_TWO_WHEELER_DETECTOR:
                try:
                    self.two_wheeler = TwoWheelerDetector()
                except Exception as e:      # optional model
                    log.warning("two-wheeler detector unavailable: %s", e)
            self.load_seconds = round(time.perf_counter() - t0, 1)
            self.state = "ready"
            log.info("models ready in %.1f s (detector: %s, ONNX: %s)", self.load_seconds,
                     self.detector.backend, device.ort_summary())
        except Exception as e:
            traceback.print_exc()
            self.error = f"{type(e).__name__}: {e}"
            self.state = "error"
        finally:
            self._ready.set()

    def wait(self, timeout: float = 300.0) -> None:
        """Block (call from a worker thread) until the models are loaded."""
        if self.state == "idle":
            self.start_loading()
        if not self._ready.wait(timeout):
            raise ModelsNotReady("Models are still loading; try again in a moment.")
        if self.state != "ready":
            raise ModelsNotReady(f"Models failed to load: {self.error}")

    @property
    def ready(self) -> bool:
        return self.state == "ready"

    def vehicle_types(self) -> list[str]:
        return list(self.detector.names) if self.detector else []

    def device_label(self) -> str:
        return f"{device.TORCH_DEVICE} FP16" if device.USE_CUDA else "cpu"


# ---------------------------------------------------------------- single-process guard
_lock_handle = None


def acquire_process_lock(path: Path) -> bool:
    """Exclusive, non-blocking lock on `path`, held for the life of the process. False if
    another backend process already holds it (e.g. uvicorn --workers 2)."""
    global _lock_handle
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a+")
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return False
    fh.seek(0)
    fh.truncate()
    fh.write(str(os.getpid()))
    fh.flush()
    _lock_handle = fh
    return True


registry = ModelRegistry()
