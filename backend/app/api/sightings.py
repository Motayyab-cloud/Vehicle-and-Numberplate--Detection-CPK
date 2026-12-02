from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime
from typing import Annotated, Iterator

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from kst import config

from ..db import repo
from ..db.engine import get_session, session_scope
from ..schemas import DeleteConfirm, DeleteOut, FacetsOut, SightingOut, SightingPage
from .errors import api_error

router = APIRouter(prefix="/api/sightings", tags=["sightings"])

CSV_COLUMNS = ["id", "run_id", "camera_id", "track_id", "vehicle_type", "det_conf",
               "plate_text", "plate_conf", "color", "color_conf", "shape", "crop_path",
               "first_seen", "last_seen", "match"]


# "database down" (OperationalError) becomes a 503 in api/errors.py
DB = Annotated[Session, Depends(get_session)]


def filters(
    plate: str = Query("", description="partial plate; O/0, B/8, S/5 ... treated alike"),
    strictness: float = Query(0.6, ge=0.0, le=1.0),
    types: Annotated[list[str], Query()] = [],
    colors: Annotated[list[str], Query()] = [],
    camera_id: str | None = None,
    run_id: uuid.UUID | None = None,
    date_from: Annotated[datetime | None, Query(alias="from")] = None,
    date_to: Annotated[datetime | None, Query(alias="to")] = None,
    sort: str | None = Query(None, description="column, '-' prefix = descending; "
                                               "default -match (plate query) or -last_seen"),
) -> repo.SightingFilter:
    return repo.SightingFilter(plate=plate, strictness=strictness, types=types, colors=colors,
                               camera_id=camera_id, run_id=run_id, date_from=date_from,
                               date_to=date_to, sort=sort)


Filters = Annotated[repo.SightingFilter, Depends(filters)]


def _crop_file(rel: str | None):
    if not rel:
        return None
    p = (config.CROPS_DIR / rel).resolve()
    root = config.CROPS_DIR.resolve()
    if root not in p.parents or not p.is_file():
        return None
    return p


def to_out(row) -> SightingOut:
    s, camera_id, match = row
    has_crop = _crop_file(s.crop_path) is not None
    return SightingOut(
        id=s.id, run_id=s.run_id.hex, camera_id=camera_id, track_id=s.track_id,
        vehicle_type=s.vehicle_type, det_conf=s.det_conf, plate_text=s.plate_text,
        plate_conf=s.plate_conf, color=s.color, color_conf=s.color_conf, shape=s.shape,
        has_crop=has_crop, crop_url=f"/api/sightings/{s.id}/crop.jpg" if has_crop else None,
        first_seen=s.first_seen, last_seen=s.last_seen,
        match=None if match is None else round(float(match), 3))


@router.get("", response_model=SightingPage)
def list_sightings(db: DB, f: Filters, page: int = Query(1, ge=1),
                   page_size: int = Query(50, ge=1, le=500)) -> SightingPage:
    total, rows = repo.search(db, f, page, page_size)
    return SightingPage(total=total, page=page, page_size=page_size,
                        items=[to_out(r) for r in rows])


@router.get("/facets", response_model=FacetsOut)
def facets(db: DB) -> FacetsOut:
    return FacetsOut(**repo.facets(db))


@router.get("/export.csv", responses={200: {"content": {"text/csv": {}}}})
def export_csv(f: Filters) -> StreamingResponse:
    def rows() -> Iterator[str]:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(CSV_COLUMNS)
        with session_scope() as s:
            for i, (sg, camera_id, match) in enumerate(repo.iter_all(s, f)):
                w.writerow([sg.id, sg.run_id.hex, camera_id, sg.track_id, sg.vehicle_type,
                            round(sg.det_conf, 4), sg.plate_text or "",
                            "" if sg.plate_conf is None else round(sg.plate_conf, 4),
                            sg.color or "",
                            "" if sg.color_conf is None else round(sg.color_conf, 4),
                            sg.shape or "", sg.crop_path or "", sg.first_seen.isoformat(),
                            sg.last_seen.isoformat(),
                            "" if match is None else round(float(match), 3)])
                if i % 200 == 0:
                    yield buf.getvalue()
                    buf.seek(0)
                    buf.truncate()
        yield buf.getvalue()

    try:                                  # fail with a JSON 503 before streaming starts
        with session_scope() as s:
            repo.search(s, f, 1, 1)
    except OperationalError:
        raise api_error(503, "Database unavailable", "db_unavailable")
    name = f"sightings_{datetime.now():%Y%m%d_%H%M%S}.csv"
    return StreamingResponse(rows(), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/{sighting_id}", response_model=SightingOut)
def get_sighting(sighting_id: int, db: DB) -> SightingOut:
    row = repo.get(db, sighting_id)
    if row is None:
        raise api_error(404, f"Unknown sighting {sighting_id}")
    return to_out(row)


@router.get("/{sighting_id}/crop.jpg", responses={200: {"content": {"image/jpeg": {}}}})
def crop(sighting_id: int, db: DB) -> FileResponse:
    row = repo.get(db, sighting_id)
    path = _crop_file(row[0].crop_path) if row else None
    if path is None:
        raise api_error(404, "No crop image for this sighting")
    return FileResponse(path, media_type="image/jpeg",
                        headers={"Cache-Control": "max-age=86400"})


@router.delete("", response_model=DeleteOut)
def delete_all(body: DeleteConfirm, db: DB) -> DeleteOut:
    if body.confirm != "DELETE":
        raise api_error(422, 'Type DELETE to confirm')
    n, crops = repo.delete_all(db)
    removed = 0
    for rel in crops:
        p = _crop_file(rel)
        if p is not None:
            try:
                p.unlink()
                removed += 1
            except OSError:
                pass
    return DeleteOut(deleted=n, crops_removed=removed)
