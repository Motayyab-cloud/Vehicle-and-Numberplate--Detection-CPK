"""Orchestrates the cascade for one camera stream:

  frame -> VehicleDetector (yollo-world.pt; optional COCO two-wheeler pass, off) -> tracker
        -> reading zone (READING_ZONE, bottom 60% of frame height):
             crossing = count + analyse (fast-alpr plate box + OCR with
             RapidOCR fallback, Pillow colour, box-geometry shape), re-analysed a few
             times while near the line
        -> per-track majority votes -> sink(record) (only vehicles that entered the zone)

The pipeline does not talk to a database. Every analysis hands a sighting record to
`sink` (the backend puts it on its db-writer queue), so inference never waits on storage.
"""
from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

import cv2
import numpy as np

from . import config, device
from .appearance import estimate_color, estimate_shape
from .image_utils import bgr_to_pil, sharpness
from .tracking import IoUTracker
from .vehicle_analysis import VehicleAnalyzer
from .vehicle_detection import Detection, VehicleDetector, merge_two_wheelers

# Keys of a "vehicles that entered the reading zone" row (live table and final summary).
# "version" is the frame number of the row's last change; clients use it for deltas.
ZONE_ROW_KEYS = ["id", "type", "conf", "plate", "color", "shape", "entered_zone",
                 "in_zone", "frame", "first_seen", "last_seen", "version"]

# One sighting record handed to the sink (see backend/app/services/db_writer.py).
Sink = Callable[[dict], None]


@dataclass
class TrackState:
    plates: Counter = field(default_factory=Counter)
    plate_best: dict = field(default_factory=dict)     # text -> best conf
    colors: Counter = field(default_factory=Counter)
    shape: str | None = None
    best_sharp: float = -1.0
    analyses: int = 0
    last_cy: float | None = None
    in_zone: bool = False
    crossed: bool = False                  # has entered the reading zone
    entered_this_frame: bool = False
    plate_rel: tuple | None = None         # plate box relative to the vehicle box (0..1)
    plate_src: str | None = None

    def summary(self) -> dict:
        plate = self.plates.most_common(1)[0][0] if self.plates else None
        color = self.colors.most_common(1)[0][0] if self.colors else None
        total_c = sum(self.colors.values()) or 1
        return {
            "plate_text": plate,
            "plate_conf": self.plate_best.get(plate),
            "color": color,
            "color_conf": (self.colors[color] / total_c) if color else None,
            "shape": self.shape,
            "in_zone": self.in_zone,
            "crossed": self.crossed,
            "entered_this_frame": self.entered_this_frame,
            "plate_rel": self.plate_rel,
            "plate_src": self.plate_src,
        }


class Pipeline:
    def __init__(self, detector: VehicleDetector, analyzer: VehicleAnalyzer,
                 sink: Sink | None = None, camera_id: str = "KHI-CAM-01",
                 two_wheeler_detector=None, zone: tuple[float, float] = config.READING_ZONE,
                 run_id: str | None = None):
        self.detector, self.analyzer, self.sink = detector, analyzer, sink
        self.two_wheeler_detector = two_wheeler_detector
        self.camera_id = camera_id
        self.zone = zone
        self.run_id = run_id or uuid.uuid4().hex       # the runs row's UUID (hex)
        self.tracker = IoUTracker()
        self.states: dict[int, TrackState] = defaultdict(TrackState)
        self.counts: Counter = Counter()          # line crossings per class
        self.seen: dict[int, dict] = {}           # unique tracks that entered the zone
        self.frame_no = 0
        config.CROPS_DIR.mkdir(parents=True, exist_ok=True)

    def detect(self, frame: np.ndarray, vehicle_conf: float) -> list[Detection]:
        dets = self.detector(frame, vehicle_conf)
        if self.two_wheeler_detector is not None:
            dets = merge_two_wheelers(dets, self.two_wheeler_detector(frame))
        return dets

    def process(self, frame: np.ndarray, vehicle_conf: float,
                plate_conf: float) -> list[Detection]:
        self.frame_no += 1
        H = frame.shape[0]
        top, bottom = self.zone[0] * H, self.zone[1] * H
        dets = self.tracker.update(self.detect(frame, vehicle_conf), self.frame_no)

        due = []
        for d in dets:
            st = self.states[d.track_id]
            x1, y1, x2, y2 = d.box
            cy = (y1 + y2) / 2
            # In the zone: centre inside it, or the box overlaps it by >= 1/3 of the zone.
            overlap = max(0.0, min(y2, bottom) - max(y1, top))
            in_zone = top <= cy <= bottom or overlap >= (bottom - top) / 3
            st.in_zone = in_zone
            # Also count vehicles that jumped over the zone between analysed frames.
            jumped = st.last_cy is not None and (
                (st.last_cy < top and cy > bottom) or (st.last_cy > bottom and cy < top))
            st.entered_this_frame = not st.crossed and (in_zone or jumped)
            if st.entered_this_frame:
                st.crossed = True
                self.counts[d.class_name] += 1
            st.last_cy = cy
            big = min(x2 - x1, y2 - y1) >= config.MIN_CROP_SIDE
            if in_zone and big and st.analyses < config.MAX_ANALYSES_PER_TRACK:
                due.append((st.analyses, -(x2 - x1) * (y2 - y1), d))
        due.sort(key=lambda t: (t[0], t[1]))      # never-analysed and biggest first
        budget = config.ANALYSES_PER_FRAME_GPU if device.USE_CUDA else config.ANALYSES_PER_FRAME
        for _, _, d in due[:budget]:
            x1, y1, x2, y2 = d.box
            self._analyze(d, self.states[d.track_id], frame[y1:y2, x1:x2], plate_conf,
                          frame.shape)
        for d in dets:
            d.info = self.states[d.track_id].summary()
        self._update_seen(dets)
        return dets

    def _update_seen(self, dets: list[Detection]) -> None:
        """Update rows only for tracks that have entered the reading zone. A row whose
        content changed gets version = frame_no (the WebSocket sends only those)."""
        clock = datetime.now().strftime("%H:%M:%S")
        visible = {d.track_id for d in dets}
        for tid, row in self.seen.items():
            if tid not in visible and row["in_zone"]:
                row["in_zone"] = False
                row["version"] = self.frame_no
        for d in dets:
            i = d.info
            if not i.get("crossed"):
                continue
            row = self.seen.get(d.track_id)
            if row is None:
                row = self.seen[d.track_id] = {
                    "id": d.track_id, "first_seen": clock, "in_zone": False, "conf": 0.0,
                    "version": self.frame_no,
                }
            new = {
                "type": d.class_name,
                "conf": round(max(d.confidence, row["conf"]), 2),
                "plate": i.get("plate_text") or "",
                "color": i.get("color") or "",
                "shape": i.get("shape") or "",
                "entered_zone": bool(i.get("crossed")),
                "in_zone": bool(i.get("in_zone")),
            }
            if any(row.get(k) != v for k, v in new.items()):
                row["version"] = self.frame_no
            row.update(new, frame=self.frame_no, last_seen=clock)

    def seen_rows(self) -> list[dict]:
        """Copies of the reading-zone rows, newest track first."""
        return [dict(self.seen[k]) for k in sorted(self.seen, reverse=True)]

    def process_photo(self, frame: np.ndarray, vehicle_conf: float,
                      plate_conf: float) -> list[Detection]:
        """Single image: no line, analyse every detected vehicle once."""
        dets = self.tracker.update(self.detect(frame, vehicle_conf), 1)
        for d in dets:
            x1, y1, x2, y2 = d.box
            if min(x2 - x1, y2 - y1) >= 8:
                self._analyze(d, self.states[d.track_id], frame[y1:y2, x1:x2], plate_conf)
            d.info = self.states[d.track_id].summary()
        return dets

    def analyze_whole_image(self, frame: np.ndarray, plate_conf: float) -> Detection:
        """Treat the full image as one vehicle (close-up photos the detector misses)."""
        h, w = frame.shape[:2]
        d = Detection((0, 0, w, h), "car", 0.0, track_id=self.tracker.next_id)
        self.tracker.next_id += 1
        self._analyze(d, self.states[d.track_id], frame, plate_conf)
        d.info = self.states[d.track_id].summary()
        return d

    def _analyze(self, d: Detection, st: TrackState, crop, plate_conf, frame_shape=None):
        info = self.analyzer.analyze(crop, plate_conf, d.class_name)
        if info.plate_box is not None and frame_shape is not None:
            # drop plate boxes that sit on burned-in camera text
            px = d.box[0] + (info.plate_box[0] + info.plate_box[2]) / 2
            py = d.box[1] + (info.plate_box[1] + info.plate_box[3]) / 2
            H, W = frame_shape[:2]
            if any(mx1 * W <= px <= mx2 * W and my1 * H <= py <= my2 * H
                   for mx1, my1, mx2, my2 in config.OSD_MASKS):
                info.plate_box, info.plate_text = None, None
        if info.plate_box is not None:
            ch, cw = crop.shape[:2]
            b = info.plate_box
            st.plate_rel = (b[0] / cw, b[1] / ch, b[2] / cw, b[3] / ch)
            st.plate_src = info.plate_source
        st.analyses += 1
        if info.plate_text:
            st.plates[info.plate_text] += 1
            st.plate_best[info.plate_text] = max(st.plate_best.get(info.plate_text, 0), info.plate_conf)
        color, _ = estimate_color(bgr_to_pil(crop))
        st.colors[color] += 1
        st.shape = estimate_shape(d.class_name, d.box)

        crop_path = None
        sharp = sharpness(crop)
        if self.sink is not None and sharp > st.best_sharp:   # keep only the sharpest shot
            st.best_sharp = sharp
            name = f"{self.run_id}_{d.track_id:04d}.jpg"       # relative to CROPS_DIR
            if cv2.imwrite(str(config.CROPS_DIR / name), crop):
                crop_path = name

        if self.sink is None:
            return
        s = st.summary()
        self.sink({
            "run_id": self.run_id, "track_id": d.track_id, "vehicle_type": d.class_name,
            "det_conf": float(d.confidence), "plate_text": s["plate_text"],
            "plate_conf": s["plate_conf"], "color": s["color"], "color_conf": s["color_conf"],
            "shape": s["shape"], "crop_path": crop_path, "seen_at": datetime.now(timezone.utc),
        })
