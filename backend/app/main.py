"""KST backend: FastAPI app.

Run (one process, one worker: the models live once in GPU memory):
    uvicorn backend.app.main:app --host 0.0.0.0 --port 8080 --workers 1
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from .settings import ROOT, settings  # noqa: I001  (must come before kst: exports KST_DEVICE)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from kst import config

from . import state
from .api import errors, photo, runs, sightings, sources, system
from .schemas import ErrorOut, WsFinished, WsStats, WsZoneRows
from .services.db_writer import DbWriter
from .services.models import acquire_process_lock

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("kst")

LOCK_FILE = config.DATA_DIR / ".backend.lock"


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.load_models and not acquire_process_lock(LOCK_FILE):
        raise RuntimeError(
            "Another KST backend process already holds the models (data/.backend.lock). "
            "Run uvicorn with --workers 1 and only one instance per machine.")
    for d in (config.CROPS_DIR, config.UPLOADS_DIR):
        d.mkdir(parents=True, exist_ok=True)
    if state.writer.ident is not None:          # app restarted in-process (tests): new thread
        state.writer = state.runs.writer = DbWriter()
    state.writer.start()
    if settings.load_models:
        state.models.start_loading()
    yield
    log.info("shutting down: stopping runs, flushing the db-writer")
    state.runs.stop_all()
    state.writer.stop()


app = FastAPI(title="Karachi Smart Traffic AI", version="2.0.0", lifespan=lifespan,
              openapi_url="/api/openapi.json", docs_url="/api/docs", redoc_url=None,
              responses={404: {"model": ErrorOut}, 409: {"model": ErrorOut},
                         422: {"model": ErrorOut}, 503: {"model": ErrorOut}})
errors.install(app)

origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
if origins:
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"],
                       allow_headers=["*"])

for r in (system.router, sources.router, runs.router, photo.router, sightings.router):
    app.include_router(r)


def custom_openapi() -> dict:
    """Standard schema + the WebSocket message models (for openapi-typescript)."""
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
    comps = schema.setdefault("components", {}).setdefault("schemas", {})
    for model in (WsStats, WsZoneRows, WsFinished):
        js = model.model_json_schema(ref_template="#/components/schemas/{model}")
        for name, sub in js.pop("$defs", {}).items():
            comps.setdefault(name, sub)
        comps[model.__name__] = js
    app.openapi_schema = schema
    return schema


app.openapi = custom_openapi


# ---------------------------------------------------------------- React build at /
dist: Path = settings.frontend_dist
if (dist / "index.html").is_file():
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path.startswith("api/"):
            from .api.errors import api_error
            raise api_error(404, f"Unknown API path /{path}")
        f = (dist / path).resolve()
        if path and f.is_file() and dist.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(dist / "index.html")      # client-side routes
else:
    @app.get("/", include_in_schema=False)
    def no_frontend() -> dict:
        return {"message": "KST backend is running. Build the UI (cd frontend; npm run build) "
                           "or use the dev server at http://localhost:5173.",
                "docs": "/api/docs", "root": str(ROOT)}
