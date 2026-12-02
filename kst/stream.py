"""Video sources with one interface: next_frame() / ended / status / progress() / release().

  * LiveCapture - RTSP / IP camera (URL) or webcam (index). A background thread pulls frames
                  continuously and keeps only the newest, so inference never lags behind real
                  time and the camera never drops us for not reading. FFmpeg over TCP with
                  low-latency flags and timeouts, auto-reconnect, and a stale-frame watchdog:
                  no new frame for STALE_AFTER_S forces a reconnect.
                  Stats for the UI: receive_fps, dropped (decoded but never analysed),
                  frame_age_ms (how old the last frame handed to inference was).
  * FileCapture - video file, read in order (no frames dropped except the chosen skip).
"""
from __future__ import annotations

import collections
import os
import socket
import threading
import time
from urllib.parse import urlsplit

import cv2

from . import config

# FFmpeg defaults to UDP for RTSP, which is often blocked / lossy (grey or no frames).
# nobuffer / low_delay / max_delay keep FFmpeg from buffering frames on its own, so the newest
# frame is really the newest. Read by OpenCV at open time; options a protocol does not know
# (e.g. for local files) are ignored.
os.environ.setdefault(
    "OPENCV_FFMPEG_CAPTURE_OPTIONS",
    "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay|max_delay;500000")

OPEN_TIMEOUT_MS = 15_000
STALE_AFTER_S = 3.0                       # watchdog: no new frame this long -> reconnect
READ_TIMEOUT_MS = int(STALE_AFTER_S * 1000)


def _ffmpeg_open(url: str, timeouts: bool, hw: bool = False) -> cv2.VideoCapture:
    """FFmpeg capture; `hw` asks for hardware video decoding (see config.HW_VIDEO_DECODE)."""
    params = [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, OPEN_TIMEOUT_MS,
              cv2.CAP_PROP_READ_TIMEOUT_MSEC, READ_TIMEOUT_MS] if timeouts else []
    params += [cv2.CAP_PROP_HW_ACCELERATION,
               cv2.VIDEO_ACCELERATION_ANY if hw else cv2.VIDEO_ACCELERATION_NONE]
    return cv2.VideoCapture(url, cv2.CAP_FFMPEG, params)


def open_source(src: str | int, hw: bool = False) -> cv2.VideoCapture:
    if isinstance(src, int):                      # webcam
        cap = cv2.VideoCapture(src, cv2.CAP_DSHOW)
    else:
        cap = _ffmpeg_open(src, timeouts=True, hw=hw)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    return cap


def diagnose(src: str | int) -> str:
    """Explain why a source failed to open: unreachable host/port vs. stream-level failure."""
    if isinstance(src, int):
        return (f"Could not open webcam {src}. Try another index, or close other apps "
                "using the camera.")
    u = urlsplit(src)
    if u.scheme.lower() not in ("rtsp", "rtsps", "http", "https", "rtmp"):
        return f"'{src}' is not a stream URL. It should look like rtsp://ip:port/path."
    host, port = u.hostname, u.port or {"rtsp": 554, "rtsps": 322, "http": 80,
                                       "https": 443, "rtmp": 1935}[u.scheme.lower()]
    try:
        socket.create_connection((host, port), timeout=5).close()
    except OSError as e:
        return (f"Nothing is reachable at {host}:{port} ({e.__class__.__name__}). The stream "
                "server is not running, or the IP / port is wrong, or a firewall blocks it. "
                "If the server runs on this PC use 127.0.0.1; RTSP servers usually use port 8554 "
                "or 554. Test the URL in VLC (Media > Open Network Stream).")
    return (f"{host}:{port} is reachable, but the stream did not open. Check the path "
            f"('{u.path or '/'}'), that something is actually publishing to it, and the "
            "username / password (URL-encode special characters, e.g. @ -> %40).")


def hw_decoding(cap: cv2.VideoCapture) -> bool:
    try:
        return int(cap.get(cv2.CAP_PROP_HW_ACCELERATION)) not in (0, -1)
    except Exception:
        return False


class LiveCapture:
    """Newest-frame reader for RTSP URLs and webcams."""

    is_file = False

    def __init__(self, src: str | int, max_reconnects: int = 10):
        """Returns immediately: connecting happens on the background thread, so the UI never
        blocks for OPEN_TIMEOUT_MS. Watch `status` / `ended` / `error`."""
        self.src = src
        self.max_reconnects = max_reconnects
        self.lost = False                 # True once connecting / reconnecting has given up
        self.connecting = True
        self.connected = False            # at least one frame received
        self.reconnecting = False
        self.error: str | None = None
        self.fps, self.hw = 0.0, False
        # stats
        self.received = 0                 # frames decoded
        self.dropped = 0                  # decoded but replaced by a newer one before analysis
        self.receive_fps = 0.0
        self.frame_age_ms = 0.0           # age of the last frame returned by next_frame()
        self.last_frame_at: float | None = None
        self._frame_t = 0.0
        self._arrivals: collections.deque = collections.deque(maxlen=200)
        self._use_hw = config.HW_VIDEO_DECODE and not isinstance(src, int)
        self._cap = None
        self._frame = None
        self._new = threading.Condition()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="capture")
        self._thread.start()

    def isOpened(self) -> bool:
        return not self.lost

    @property
    def ended(self) -> bool:
        return self.lost

    @property
    def status(self) -> str:
        if self.connecting:
            return f"Connecting to camera (up to {OPEN_TIMEOUT_MS // 1000} s)..."
        if self.reconnecting:
            return "Reconnecting to camera..."
        if self.stale:
            return f"No new camera frame for {STALE_AFTER_S:.0f} s..."
        return "Waiting for camera frames..."

    @property
    def stale(self) -> bool:
        return (self.last_frame_at is not None and not self.lost
                and time.monotonic() - self.last_frame_at > STALE_AFTER_S)

    def progress(self):
        return None

    def next_frame(self, timeout: float = 0.5):
        """Newest frame not returned before, waiting up to `timeout` s; None if none arrived."""
        with self._new:
            if self._frame is None and not self.lost and not self._stop.is_set():
                self._new.wait(timeout)
            frame, self._frame = self._frame, None
            if frame is not None:
                self.frame_age_ms = (time.monotonic() - self._frame_t) * 1000
        return frame

    def release(self) -> None:
        self._stop.set()
        with self._new:
            self._new.notify_all()
        # the thread releases the capture on exit (it may be mid-connect: don't wait long)
        self._thread.join(timeout=1.0)

    def _give_up(self, msg: str) -> None:
        self.error, self.lost = msg, True
        with self._new:
            self._new.notify_all()

    def _run(self) -> None:
        try:
            self._cap = open_source(self.src, self._use_hw)
            self.connecting = False
            if self._stop.is_set():
                return
            if not self._cap.isOpened():
                self._give_up(diagnose(self.src))
                return
            self.fps = self._cap.get(cv2.CAP_PROP_FPS) or 0.0
            self.hw = hw_decoding(self._cap)
            self._loop()
        except Exception as e:
            self._give_up(f"Camera error: {type(e).__name__}: {e}")
        finally:
            self.connecting = False
            if self._cap is not None:
                self._cap.release()

    def _loop(self) -> None:
        failures = 0
        while not self._stop.is_set():
            ok, frame = self._cap.read()
            if ok and frame is not None:
                failures = 0
                self.reconnecting = False
                self.connected = True
                now = time.monotonic()
                # frames per second over the last 2 s: robust to the burst of buffered
                # frames FFmpeg delivers right after a (re)connect
                arr = self._arrivals
                arr.append(now)
                while arr and now - arr[0] > 2.0:
                    arr.popleft()
                span = now - arr[0]
                self.receive_fps = (len(arr) - 1) / span if span >= 0.5 else self.receive_fps
                self.last_frame_at = now
                self.received += 1
                with self._new:
                    if self._frame is not None:
                        self.dropped += 1
                    self._frame, self._frame_t = frame, now
                    self._new.notify_all()
                continue
            # read failed or timed out (READ_TIMEOUT_MS = the stale-frame watchdog)
            if self.hw:                   # HW decoder failing: switch to CPU decoding for good
                self._use_hw = False
                failures = 0
            failures += 1                 # read failed: reconnect with backoff
            if failures > self.max_reconnects:
                self._give_up("Camera signal lost (reconnecting failed).")
                return
            self.reconnecting = True
            self._cap.release()
            if self._stop.wait(min(2 ** failures, 10)):
                return
            self._cap = open_source(self.src, self._use_hw)
            self.hw = hw_decoding(self._cap)


class FileCapture:
    """Sequential reader for video files: analyse one frame, drop `skip`, repeat."""

    is_file = True
    status = "Reading video..."
    connecting = reconnecting = stale = False
    connected = True
    error = None
    dropped = 0                 # skipped frames are a choice, not drops
    frame_age_ms = 0.0

    def __init__(self, path: str, skip: int = 0):
        self.skip = skip
        self._cap = _ffmpeg_open(path, timeouts=False, hw=config.HW_VIDEO_DECODE)
        self.fps = self._cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.total = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self.hw = hw_decoding(self._cap)
        self.receive_fps = self.fps
        self.ended = False
        self._first = True

    def isOpened(self) -> bool:
        return self._cap.isOpened()

    def next_frame(self, timeout: float = 0.0):
        if not self._first:
            for _ in range(self.skip):
                if not self._cap.grab():
                    self.ended = True
                    return None
        self._first = False
        ok, frame = self._cap.read()
        if not ok:
            self.ended = True
            return None
        return frame

    def progress(self):
        if not self.total:
            return None
        return int(self._cap.get(cv2.CAP_PROP_POS_FRAMES)), self.total

    def release(self) -> None:
        self._cap.release()


# Backwards-compatible name.
RtspStream = LiveCapture
