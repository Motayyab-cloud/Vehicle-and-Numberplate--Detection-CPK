"""Streamer API for Laptop S: tells the KST backend which streams exist and which are live.

    GET /streams -> [{name, ready, rtsp_url, webrtc_url}]
    GET /health  -> {status, mediamtx}

Reads MediaMTX's local control API (127.0.0.1:9997). The URLs use the host name the
caller used to reach this API, so they are correct from the KST laptop without config.
Override with STREAMER_HOST=<ip> if needed.

Run:  python -m uvicorn streamer_api:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import os

import httpx
from fastapi import FastAPI, Request

MEDIAMTX_API = os.environ.get("MEDIAMTX_API", "http://127.0.0.1:9997")
RTSP_PORT = int(os.environ.get("RTSP_PORT", "8554"))
WEBRTC_PORT = int(os.environ.get("WEBRTC_PORT", "8889"))
HOST = os.environ.get("STREAMER_HOST", "")

app = FastAPI(title="KST Streamer API")


async def _mediamtx(path: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=2.0) as c:
        r = await c.get(f"{MEDIAMTX_API}{path}", params={"itemsPerPage": 1000})
        r.raise_for_status()
        return r.json().get("items", [])


@app.get("/streams")
async def streams(request: Request) -> list[dict]:
    host = HOST or request.url.hostname or "127.0.0.1"
    # configured paths (exist even while FFmpeg is restarting) + live state of each
    configured = [p["name"] for p in await _mediamtx("/v3/config/paths/list")
                  if p.get("name") and not p["name"].startswith("~") and p["name"] != "all_others"]
    live = {p["name"]: bool(p.get("ready")) for p in await _mediamtx("/v3/paths/list")}
    names = list(dict.fromkeys(configured + list(live)))
    return [{"name": n, "ready": live.get(n, False),
             "rtsp_url": f"rtsp://{host}:{RTSP_PORT}/{n}",
             "webrtc_url": f"http://{host}:{WEBRTC_PORT}/{n}"} for n in names]


@app.get("/health")
async def health() -> dict:
    try:
        await _mediamtx("/v3/paths/list")
        return {"status": "ok", "mediamtx": "up"}
    except httpx.HTTPError as e:
        return {"status": "degraded", "mediamtx": f"down ({type(e).__name__})"}
