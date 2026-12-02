"""One-off: copy the old Streamlit SQLite records into Postgres.

    python -m backend.scripts.import_sqlite [--sqlite data/traffic_records.sqlite3]

Safe to run twice: old run ids map to fixed UUIDs (uuid5) and sightings upsert on
(run_id, track_id). Crop images referenced by absolute paths are copied into data/crops
when they live elsewhere, and stored by file name (relative to data/crops).
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from backend.app.settings import ROOT  # noqa: F401  (loads .env first)
from backend.app.db import repo
from backend.app.db.engine import session_scope
from kst import config

NAMESPACE = uuid.UUID("5f1f8f4e-6c2b-4b8e-9a51-0d1f3c0e7a10")


def source_type(camera_id: str) -> str:
    c = camera_id.upper()
    for prefix, t in (("KHI-RTSP", "rtsp"), ("KHI-UPLOAD", "upload"), ("KHI-DEMO", "demo"),
                      ("KHI-PHOTO", "photo"), ("CAM-", "webcam"), ("KHI-STREAM", "streamer")):
        if c.startswith(prefix):
            return t
    return "rtsp"


def ts(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    d = datetime.fromisoformat(value)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def crop_name(path: str | None) -> str | None:
    if not path:
        return None
    src = Path(path)
    if not src.is_absolute():
        src = ROOT / src
    dst = config.CROPS_DIR / src.name
    if dst.is_file():
        return src.name
    if src.is_file():
        config.CROPS_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return src.name
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sqlite", type=Path, default=config.DATA_DIR / "traffic_records.sqlite3")
    args = ap.parse_args()
    if not args.sqlite.is_file():
        raise SystemExit(f"{args.sqlite} not found")

    con = sqlite3.connect(f"file:{args.sqlite}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute("SELECT * FROM sightings ORDER BY id").fetchall()
    con.close()

    runs: dict[str, dict] = {}
    sightings = []
    missing_crops = 0
    for r in rows:
        rid = uuid.uuid5(NAMESPACE, r["run_id"])
        first, last = ts(r["first_seen"]), ts(r["last_seen"])
        run = runs.setdefault(r["run_id"], {
            "id": rid, "camera_id": r["camera_id"], "source_type": source_type(r["camera_id"]),
            "source_ref": f"sqlite import ({r['run_id']})", "started_at": first,
            "ended_at": last, "end_reason": "imported from SQLite", "device": "unknown",
            "settings": {}})
        run["started_at"] = min(run["started_at"], first)
        run["ended_at"] = max(run["ended_at"], last)
        crop = crop_name(r["crop_path"])
        missing_crops += bool(r["crop_path"]) and crop is None
        row = repo.to_row({
            "run_id": rid, "track_id": r["track_id"], "vehicle_type": r["vehicle_type"],
            "det_conf": r["det_conf"], "plate_text": r["plate_text"],
            "plate_conf": r["plate_conf"], "color": r["color"], "color_conf": r["color_conf"],
            "shape": r["shape"], "crop_path": crop, "seen_at": last})
        row["first_seen"] = first
        sightings.append(row)

    with session_scope() as s:
        repo.insert_runs(s, list(runs.values()))
        for i in range(0, len(sightings), 1000):
            repo.upsert_sightings(s, sightings[i:i + 1000])
    print(f"imported {len(sightings)} sightings in {len(runs)} runs "
          f"({missing_crops} crop images not found)")


if __name__ == "__main__":
    main()
