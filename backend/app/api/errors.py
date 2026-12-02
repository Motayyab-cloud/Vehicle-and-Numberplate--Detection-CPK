"""Every error leaves the API as {error, detail}."""
from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..services.models import ModelsNotReady
from ..services.runs import RunConflict, RunNotFound
from ..services.streamer_client import StreamerUnavailable

_NAMES = {400: "bad_request", 404: "not_found", 405: "method_not_allowed", 409: "conflict",
          413: "too_large", 422: "validation_error", 503: "unavailable"}


def api_error(status: int, detail=None, error: str | None = None) -> HTTPException:
    return HTTPException(status, detail={"error": error or _NAMES.get(status, "error"),
                                         "detail": detail})


def _body(status: int, detail) -> dict:
    if isinstance(detail, dict) and "error" in detail:
        return {"error": detail["error"], "detail": detail.get("detail")}
    return {"error": _NAMES.get(status, "error"), "detail": detail}


def install(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def http_exc(_: Request, e: StarletteHTTPException):
        return JSONResponse(_body(e.status_code, e.detail), status_code=e.status_code,
                            headers=getattr(e, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def validation(_: Request, e: RequestValidationError):
        return JSONResponse({"error": "validation_error",
                             "detail": jsonable(e.errors())}, status_code=422)

    @app.exception_handler(RunNotFound)
    async def not_found(_: Request, e: RunNotFound):
        return JSONResponse({"error": "not_found", "detail": f"Unknown run {e.args[0]}"}, 404)

    @app.exception_handler(RunConflict)
    async def conflict(_: Request, e: RunConflict):
        return JSONResponse({"error": "conflict", "detail": str(e)}, 409)

    @app.exception_handler(ModelsNotReady)
    async def models_not_ready(_: Request, e: ModelsNotReady):
        return JSONResponse({"error": "models_not_ready", "detail": str(e)}, 503)

    @app.exception_handler(OperationalError)
    async def db_down(_: Request, e: OperationalError):
        return JSONResponse({"error": "db_unavailable",
                             "detail": "Database unavailable: "
                                       + str(e.orig or e).splitlines()[0][:200]}, 503)

    @app.exception_handler(StreamerUnavailable)
    async def streamer_down(_: Request, e: StreamerUnavailable):
        return JSONResponse({"error": "streamer_unavailable", "detail": str(e)}, 503)


def jsonable(errors):
    from fastapi.encoders import jsonable_encoder
    return jsonable_encoder(errors, custom_encoder={Exception: str, bytes: lambda b: "<bytes>"})
