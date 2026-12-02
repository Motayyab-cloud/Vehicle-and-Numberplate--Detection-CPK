"""Client for the Streamer API on Laptop S (streamer/streamer_api.py): GET /streams."""
from __future__ import annotations

import httpx

from ..settings import settings


class StreamerUnavailable(RuntimeError):
    pass


def configured() -> bool:
    return bool(settings.streamer_api.strip())


async def list_streams(timeout: float = 2.0) -> list[dict]:
    """[{name, ready, rtsp_url, webrtc_url}]. Raises StreamerUnavailable."""
    if not configured():
        raise StreamerUnavailable("STREAMER_API is not set")
    url = settings.streamer_api.rstrip("/") + "/streams"
    try:
        async with httpx.AsyncClient(timeout=timeout) as c:
            r = await c.get(url)
            r.raise_for_status()
            data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise StreamerUnavailable(f"Streamer API at {settings.streamer_api} is not reachable "
                                  f"({type(e).__name__})") from e
    items = data.get("streams", []) if isinstance(data, dict) else data
    return [{"name": str(s.get("name", "")), "ready": bool(s.get("ready")),
             "rtsp_url": s.get("rtsp_url") or "", "webrtc_url": s.get("webrtc_url")}
            for s in items if isinstance(s, dict) and s.get("name")]


async def resolve(name: str) -> dict:
    for s in await list_streams():
        if s["name"] == name:
            return s
    raise KeyError(name)
