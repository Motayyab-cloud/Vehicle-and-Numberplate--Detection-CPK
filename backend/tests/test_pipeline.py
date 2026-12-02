"""kst pipeline + LiveRunner with fake models (no weights needed)."""
from __future__ import annotations

import time

import numpy as np

from kst.live import LiveRunner
from kst.pipeline import ZONE_ROW_KEYS, Pipeline
from kst.vehicle_analysis import VehicleInfo
from kst.vehicle_detection import Detection


class FakeDetector:
    names = ["car"]

    def __init__(self):
        self.y = 0

    def __call__(self, frame, conf):
        self.y += 40                              # one car driving down the frame
        return [Detection((100, self.y, 260, self.y + 120), "car", 0.9)]


class FakeAnalyzer:
    def analyze(self, crop, plate_conf, vehicle_type="car"):
        return VehicleInfo(plate_text="BKA 492", plate_conf=0.8, plate_box=(10, 80, 60, 100),
                           plate_source="fake")


class FakeSource:
    is_file, connected, connecting, reconnecting, stale = False, True, False, False, False
    status, error, receive_fps, dropped, frame_age_ms = "ok", None, 25.0, 0, 12.0

    def __init__(self, n):
        self.n, self.ended, self.released = n, False, False

    def next_frame(self, timeout=0.5):
        if self.n == 0:
            self.ended = True
            return None
        self.n -= 1
        return np.full((480, 640, 3), 90, np.uint8)

    def progress(self):
        return None

    def release(self):
        self.released = True


def test_zone_rows_have_versions_and_sink_gets_records(tmp_path, monkeypatch):
    from kst import config
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path)
    recs = []
    pl = Pipeline(FakeDetector(), FakeAnalyzer(), sink=recs.append, camera_id="T")
    frame = np.full((480, 640, 3), 90, np.uint8)
    versions = []
    for _ in range(8):
        pl.process(frame, 0.25, 0.15)
        rows = pl.seen_rows()
        if rows:
            versions.append(rows[0]["version"])
    assert rows and set(rows[0]) == set(ZONE_ROW_KEYS)
    assert rows[0]["plate"] == "BKA 492" and rows[0]["entered_zone"]
    assert versions == sorted(versions)                     # monotonic
    assert recs and recs[0]["run_id"] == pl.run_id and recs[0]["plate_text"] == "BKA 492"
    assert recs[0]["crop_path"] and "/" not in recs[0]["crop_path"]   # relative name
    assert (tmp_path / recs[0]["crop_path"]).is_file()


def test_live_runner_finishes_and_calls_on_done(tmp_path, monkeypatch):
    from kst import config
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path)
    done = []
    src = FakeSource(5)
    r = LiveRunner(src, Pipeline(FakeDetector(), FakeAnalyzer()), 0.25, 0.15,
                   on_done=done.append)
    r.start()
    r.join(10)
    snap = r.snapshot()
    assert done == [r] and src.released
    assert r.done_reason == "Camera signal lost" and snap.frame_no == 5
    assert snap.jpeg and snap.receive_fps == 25.0 and snap.frame_age_ms == 12.0


def test_live_runner_idle_timeout():
    src = FakeSource(10_000)

    class Slow(FakeSource):
        def next_frame(self, timeout=0.5):
            time.sleep(0.01)
            return None

    r = LiveRunner(Slow(1), Pipeline(FakeDetector(), FakeAnalyzer()), 0.25, 0.15,
                   idle_timeout_s=0.3)
    r.start()
    r.join(5)
    assert not r.is_alive() and "no client watched" in r.done_reason
    del src
