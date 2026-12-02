"""Request / response models: the OpenAPI contract (/api/openapi.json). The frontend's
src/api/types.ts is generated from it (npm run gen:api); do not hand-write API types."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

SourceType = Literal["streamer", "rtsp", "webcam", "upload", "demo"]
RunStatus = Literal["connecting", "running", "reconnecting", "finished", "error"]


class ErrorOut(BaseModel):
    error: str
    detail: str | list | dict | None = None


# ---------------------------------------------------------------- system
class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    db: Literal["up", "down"]
    models_loaded: bool
    models_state: Literal["idle", "loading", "ready", "error"]
    streamer: Literal["up", "down", "not_configured"]
    db_writer: dict


class ModelInfo(BaseModel):
    stage: str
    model: str
    status: str
    ok: bool
    classes: list[str] = []
    provider: str | None = None


class SystemOut(BaseModel):
    torch_device: str
    torch_summary: str
    use_cuda: bool
    gpu_name: str | None
    gpu_mem_gb: float | None
    torch_fallback_reason: str | None
    onnx_summary: str
    onnx_verified: bool
    onnx_fallback_reason: str | None
    forced_device: str | None
    models_state: str
    models_error: str | None
    models_load_seconds: float | None
    models: list[ModelInfo]
    vehicle_types: list[str]
    color_names: list[str]
    config: dict


# ---------------------------------------------------------------- sources
class StreamerStream(BaseModel):
    name: str
    ready: bool
    rtsp_url: str
    webrtc_url: str | None = None


class StreamerSources(BaseModel):
    configured: bool
    reachable: bool
    api_url: str | None
    error: str | None = None
    streams: list[StreamerStream] = []


class UploadOut(BaseModel):
    upload_id: str
    filename: str
    frames: int
    fps: float
    size_bytes: int
    uploaded_at: str


class SourcesOut(BaseModel):
    streamer: StreamerSources
    webcam_indexes: list[int]
    uploads: list[UploadOut]
    demo_available: bool
    default_skip: int
    default_vehicle_conf: float
    default_plate_conf: float


# ---------------------------------------------------------------- runs
class SourceSpec(BaseModel):
    type: SourceType
    ref: str | None = Field(None, description="stream name / RTSP URL / webcam index / "
                                              "upload_id; ignored for demo")


class RunCreate(BaseModel):
    source: SourceSpec
    vehicle_conf: float = Field(0.25, ge=0.01, le=0.99)
    plate_conf: float = Field(0.15, ge=0.01, le=0.99)
    skip: int | None = Field(None, ge=0, le=60, description="files only; default per device")


class RunPatch(BaseModel):
    vehicle_conf: float | None = Field(None, ge=0.01, le=0.99)
    plate_conf: float | None = Field(None, ge=0.01, le=0.99)


class ZoneRow(BaseModel):
    id: int
    type: str
    conf: float
    plate: str
    color: str
    shape: str
    entered_zone: bool
    in_zone: bool
    frame: int
    first_seen: str
    last_seen: str
    version: int


class RunStats(BaseModel):
    status: RunStatus
    status_text: str
    frame_no: int
    fps: float
    infer_ms: float
    receive_fps: float
    frame_age_ms: float
    dropped: int
    in_frame: int
    zone_vehicles: int
    read_in_zone: int
    tracks: int
    counts: dict[str, int]
    type_counts: dict[str, int]
    progress: list[int] | None = None


class RunSummary(BaseModel):
    reason: str | None
    camera_id: str
    counts: dict[str, int]
    type_counts: dict[str, int]
    tracks: int
    zone_vehicles: int
    read_in_zone: int
    frames: int
    rows: list[ZoneRow]
    error: str | None


class RunOut(BaseModel):
    id: str
    camera_id: str
    source_type: SourceType
    source_ref: str
    status: RunStatus
    error: str | None
    started_at: datetime
    ended_at: datetime | None
    device: str
    hw_decode: bool
    is_file: bool
    settings: dict
    stats: RunStats
    summary: RunSummary | None = None


class RunCreated(BaseModel):
    run_id: str
    camera_id: str


# WebSocket /api/runs/{id}/events messages (added to the OpenAPI components for codegen)
class WsStats(RunStats):
    type: Literal["stats"] = "stats"
    run_id: str


class WsZoneRows(BaseModel):
    type: Literal["zone_rows"] = "zone_rows"
    full: bool = Field(description="true: replace the whole table; false: upsert these rows")
    rows: list[ZoneRow]


class WsFinished(BaseModel):
    type: Literal["finished"] = "finished"
    status: RunStatus
    summary: RunSummary | None


# ---------------------------------------------------------------- photo
class PhotoDetection(BaseModel):
    id: int
    box: list[int]
    type: str
    conf: float
    plate: str | None
    plate_conf: float | None
    color: str | None
    color_conf: float | None
    shape: str | None
    plate_source: str | None


class PhotoOut(BaseModel):
    photo_id: str
    detections: list[PhotoDetection]
    annotated_jpeg_url: str
    whole_image_fallback: bool
    width: int
    height: int
    saved: bool


# ---------------------------------------------------------------- sightings
class SightingOut(BaseModel):
    id: int
    run_id: str
    camera_id: str
    track_id: int
    vehicle_type: str
    det_conf: float
    plate_text: str | None
    plate_conf: float | None
    color: str | None
    color_conf: float | None
    shape: str | None
    has_crop: bool
    crop_url: str | None
    first_seen: datetime
    last_seen: datetime
    match: float | None = None


class SightingPage(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[SightingOut]


class FacetsOut(BaseModel):
    types: list[str]
    colors: list[str]
    cameras: list[str]


class DeleteConfirm(BaseModel):
    confirm: str = Field(description='must be exactly "DELETE"')


class DeleteOut(BaseModel):
    deleted: int
    crops_removed: int
