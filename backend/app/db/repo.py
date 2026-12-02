"""Queries: batched upserts (db-writer), search, records, export, delete."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterator, Sequence

from sqlalchemy import Float, Select, and_, case, cast, delete, func, literal, null, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from kst.plate_text import fuzzy_key, normalize_plate

from .models import Run, Sighting


# ---------------------------------------------------------------- writes (db-writer thread)
def merge_records(recs: Sequence[dict]) -> list[dict]:
    """Collapse records for the same (run_id, track_id) inside one batch, with the same
    rules the upsert uses (a statement may not touch one row twice). Later non-null values
    win, det_conf keeps the max, first_seen the earliest and last_seen the latest."""
    out: dict[tuple, dict] = {}
    for r in recs:
        key = (r["run_id"], r["track_id"])
        cur = out.get(key)
        if cur is None:
            out[key] = dict(r)
            continue
        for k, v in r.items():
            if k == "det_conf":
                cur[k] = max(cur[k], v)
            elif k == "first_seen":
                cur[k] = min(cur[k], v)
            elif k == "last_seen":
                cur[k] = max(cur[k], v)
            elif v is not None:
                cur[k] = v
    return list(out.values())


def to_row(rec: dict) -> dict:
    """Pipeline sink record -> sightings row values."""
    def f(v):
        return None if v is None else float(v)

    plate = rec.get("plate_text") or None
    ts = rec.get("seen_at") or datetime.now().astimezone()
    return {
        "run_id": uuid.UUID(str(rec["run_id"])),
        "track_id": int(rec["track_id"]),
        "vehicle_type": rec["vehicle_type"],
        "det_conf": float(rec["det_conf"]),
        "plate_text": plate,
        "plate_norm": normalize_plate(plate) or None,
        "plate_fuzzy": fuzzy_key(plate) or None,
        "plate_conf": f(rec.get("plate_conf")),
        "color": rec.get("color"),
        "color_conf": f(rec.get("color_conf")),
        "shape": rec.get("shape"),
        "crop_path": rec.get("crop_path"),
        "first_seen": rec.get("first_seen") or ts,
        "last_seen": ts,
    }


def upsert_sightings(s: Session, rows: Sequence[dict]) -> int:
    rows = merge_records(rows)
    if not rows:
        return 0
    stmt = insert(Sighting).values(rows)
    ex = stmt.excluded
    t = Sighting.__table__.c
    stmt = stmt.on_conflict_do_update(
        constraint="uq_sightings_run_track",
        set_={
            "vehicle_type": ex.vehicle_type,
            "det_conf": func.greatest(t.det_conf, ex.det_conf),
            "plate_text": func.coalesce(ex.plate_text, t.plate_text),
            "plate_norm": func.coalesce(ex.plate_norm, t.plate_norm),
            "plate_fuzzy": func.coalesce(ex.plate_fuzzy, t.plate_fuzzy),
            "plate_conf": func.coalesce(ex.plate_conf, t.plate_conf),
            "color": func.coalesce(ex.color, t.color),
            "color_conf": func.coalesce(ex.color_conf, t.color_conf),
            "shape": func.coalesce(ex.shape, t.shape),
            "crop_path": func.coalesce(ex.crop_path, t.crop_path),
            "last_seen": func.greatest(t.last_seen, ex.last_seen),
        })
    s.execute(stmt)
    return len(rows)


def insert_runs(s: Session, runs: Sequence[dict]) -> None:
    if runs:
        s.execute(insert(Run).values(list(runs)).on_conflict_do_nothing(index_elements=["id"]))


def end_run(s: Session, run_id: str, ended_at: datetime, reason: str | None) -> None:
    s.execute(update(Run).where(Run.id == uuid.UUID(str(run_id)))
              .values(ended_at=ended_at, end_reason=reason))


# ---------------------------------------------------------------- reads
SORT_COLUMNS: dict[str, Any] = {
    "id": Sighting.id, "last_seen": Sighting.last_seen, "first_seen": Sighting.first_seen,
    "plate": Sighting.plate_text, "type": Sighting.vehicle_type, "color": Sighting.color,
    "det_conf": Sighting.det_conf, "plate_conf": Sighting.plate_conf,
    "camera_id": Run.camera_id, "track_id": Sighting.track_id,
}


@dataclass
class SightingFilter:
    plate: str = ""
    strictness: float = 0.6
    types: list[str] = field(default_factory=list)
    colors: list[str] = field(default_factory=list)
    camera_id: str | None = None
    run_id: uuid.UUID | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    sort: str | None = None             # "last_seen" / "-last_seen" / "-match" ...


def _match_expr(q: str):
    """1.0 for a partial (substring) match on the fuzzy key, else the best of trigram
    similarity and a Levenshtein ratio (close to the old SequenceMatcher scores)."""
    pf = Sighting.plate_fuzzy
    lev = 1.0 - cast(func.levenshtein(pf, q), Float) / func.greatest(
        func.length(pf), len(q))
    return case((pf.like(f"%{q}%"), literal(1.0, Float)),
                else_=func.greatest(cast(func.similarity(pf, q), Float), lev))


def _query(f: SightingFilter) -> tuple[Select, Any]:
    q = fuzzy_key(f.plate)
    match = _match_expr(q) if q else cast(null(), Float)
    stmt = select(Sighting, Run.camera_id, match.label("match")).join(Run)
    conds = []
    if q:
        conds += [Sighting.plate_fuzzy.is_not(None), match >= f.strictness]
    if f.types:
        conds.append(Sighting.vehicle_type.in_(f.types))
    if f.colors:
        conds.append(Sighting.color.in_(f.colors))
    if f.camera_id:
        conds.append(Run.camera_id == f.camera_id)
    if f.run_id:
        conds.append(Sighting.run_id == f.run_id)
    if f.date_from:
        conds.append(Sighting.last_seen >= f.date_from)
    if f.date_to:
        conds.append(Sighting.first_seen <= f.date_to)
    if conds:
        stmt = stmt.where(and_(*conds))

    sort = f.sort or ("-match" if q else "-last_seen")
    desc = sort.startswith("-")
    key = sort.lstrip("-+")
    col = match if key == "match" and q else SORT_COLUMNS.get(key, Sighting.last_seen)
    order = col.desc().nulls_last() if desc else col.asc().nulls_last()
    stmt = stmt.order_by(order, Sighting.id.desc())
    return stmt, match


def search(s: Session, f: SightingFilter, page: int = 1, page_size: int = 50):
    stmt, _ = _query(f)
    total = s.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = s.execute(stmt.limit(page_size).offset((page - 1) * page_size)).all()
    return total or 0, rows


def iter_all(s: Session, f: SightingFilter) -> Iterator[Any]:
    stmt, _ = _query(f)
    yield from s.execute(stmt.execution_options(yield_per=500))


def get(s: Session, sighting_id: int):
    stmt = select(Sighting, Run.camera_id, cast(null(), Float).label("match")).join(Run) \
        .where(Sighting.id == sighting_id)
    return s.execute(stmt).first()


def delete_all(s: Session) -> tuple[int, list[str]]:
    crops = [c for c in s.scalars(select(Sighting.crop_path).where(
        Sighting.crop_path.is_not(None)))]
    n = s.execute(delete(Sighting)).rowcount or 0
    return n, crops


def facets(s: Session) -> dict:
    """Distinct values present in the data (filter dropdowns)."""
    return {
        "types": sorted(t for t in s.scalars(select(Sighting.vehicle_type).distinct()) if t),
        "colors": sorted(c for c in s.scalars(select(Sighting.color).distinct()) if c),
        "cameras": sorted(c for c in s.scalars(select(Run.camera_id).distinct()) if c),
    }
