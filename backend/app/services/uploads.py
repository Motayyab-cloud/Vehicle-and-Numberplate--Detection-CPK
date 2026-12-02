"""Uploaded videos (data/uploads/<id><ext> + <id>.json) and the extracted demo video."""
from __future__ import annotations

import json
import shutil
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO

import cv2

from kst import config

VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v", ".ts"}
DEMO_PATH = config.UPLOADS_DIR / "_demo.mp4"


def _probe(path: Path) -> tuple[int, float]:
    cap = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
    try:
        if not cap.isOpened():
            return 0, 0.0
        return int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0), float(cap.get(cv2.CAP_PROP_FPS) or 0)
    finally:
        cap.release()


def save(fileobj: BinaryIO, filename: str, max_bytes: int) -> dict:
    ext = Path(filename or "").suffix.lower() or ".mp4"
    if ext not in VIDEO_EXTS:
        raise ValueError(f"Unsupported video type '{ext}'. Use one of: "
                         + ", ".join(sorted(VIDEO_EXTS)))
    config.UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    upload_id = uuid.uuid4().hex[:12]
    path = config.UPLOADS_DIR / f"{upload_id}{ext}"
    size = 0
    with open(path, "wb") as out:
        while chunk := fileobj.read(1 << 20):
            size += len(chunk)
            if size > max_bytes:
                out.close()
                path.unlink(missing_ok=True)
                raise ValueError(f"File is larger than {max_bytes // (1 << 20)} MB")
            out.write(chunk)
    frames, fps = _probe(path)
    if frames == 0 and fps == 0:
        path.unlink(missing_ok=True)
        raise ValueError("This file could not be opened as a video.")
    meta = {"upload_id": upload_id, "filename": Path(filename).name, "frames": frames,
            "fps": round(fps, 2), "size_bytes": size, "path": path.name,
            "uploaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (config.UPLOADS_DIR / f"{upload_id}.json").write_text(json.dumps(meta), encoding="utf-8")
    return meta


def list_uploads() -> list[dict]:
    if not config.UPLOADS_DIR.exists():
        return []
    out = []
    for p in config.UPLOADS_DIR.glob("*.json"):
        try:
            meta = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (config.UPLOADS_DIR / meta.get("path", "")).is_file():
            out.append(meta)
    return sorted(out, key=lambda m: m.get("uploaded_at", ""), reverse=True)


def get(upload_id: str) -> tuple[Path, dict]:
    if not upload_id.isalnum():
        raise KeyError(upload_id)
    meta_path = config.UPLOADS_DIR / f"{upload_id}.json"
    if not meta_path.is_file():
        raise KeyError(upload_id)
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    path = config.UPLOADS_DIR / meta["path"]
    if not path.is_file():
        raise KeyError(upload_id)
    return path, meta


def demo_available() -> bool:
    return DEMO_PATH.is_file() or config.DEMO_ARCHIVE.is_file()


def demo_path() -> Path:
    """The demo video, extracted from member1_outputs.zip once."""
    if not DEMO_PATH.is_file():
        if not config.DEMO_ARCHIVE.is_file():
            raise FileNotFoundError(f"{config.DEMO_ARCHIVE.name} is missing")
        config.UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        tmp = DEMO_PATH.with_suffix(".part")
        with zipfile.ZipFile(config.DEMO_ARCHIVE) as z, z.open(config.DEMO_VIDEO_MEMBER) as src, \
                open(tmp, "wb") as dst:
            shutil.copyfileobj(src, dst)
        tmp.replace(DEMO_PATH)
    return DEMO_PATH
