# Implementation plan: KST web app (React + FastAPI + PostgreSQL)

Status: **implemented (phases 0–5)** in this repository on 2026-11-28; phase 6 (optional) not started.
Differences from the plan are listed in section 13. The Streamlit UI has been removed.

The Streamlit UI (`app.py`) is replaced by:

- **Frontend:** React + TypeScript (Vite)
- **Backend:** FastAPI, which runs the existing KST models on the GPU
- **Database:** PostgreSQL in Docker, replacing SQLite

The AI pipeline stays the same: detect → track → reading zone → plate + colour + shape →
vote → save. Only the UI and the storage change.

## 0. Decisions

| Topic | Decision |
|---|---|
| KST laptop ("Laptop K") | HP Omen 16, RTX 5060 Laptop GPU (8 GB), Windows 11. CUDA device `cuda:0` (Task Manager "GPU 1") |
| Streamer laptop ("Laptop S") | Separate laptop on the same LAN. Loops a recorded video as an RTSP "camera" (section 9) |
| Frontend | React 18 + TypeScript + Vite, Tailwind CSS + shadcn/ui, TanStack Query |
| Backend | FastAPI + Uvicorn, **one process, one worker** (the models live once in GPU memory) |
| Database | PostgreSQL 16 in Docker (docker compose), SQLAlchemy 2 + psycopg 3 + Alembic |
| Backend runs | **Natively on Windows** (direct CUDA access); only Postgres runs in Docker |
| AI code | The existing `kst/` package is reused; only storage and the UI glue change |
| Live video to the browser | Annotated frames as **MJPEG**; stats and table rows over a **WebSocket** |
| Recording | Not needed (live only) |

## 1. Architecture

```
┌──────────── Laptop S: STREAMER ────────────┐
│ looped video → FFmpeg → MediaMTX           │── RTSP :8554 ──────────────┐
│ Streamer API :8000  GET /streams           │── HTTP ─────────────┐      │
└────────────────────────────────────────────┘                     │      │
                                LAN                                │      │
┌──────────── Laptop K: HP Omen 16 (RTX 5060) ─────────────────────┼──────┼───────────┐
│                                                                  ▼      ▼           │
│  ┌─────────────── FastAPI backend :8080 (single process) ─────────────────────────┐ │
│  │ api/      REST routers + WebSocket + MJPEG                                     │ │
│  │ services/ RunManager ── LiveRunner threads (kst.live)                          │ │
│  │             └─ LiveCapture (kst.stream) ── newest RTSP frame                   │ │
│  │             └─ Pipeline (kst.pipeline) ── GPU: YOLO-World, plates, OCR         │ │
│  │           DbWriter thread ── queue → batched INSERT/UPSERT                     │ │
│  │           ModelRegistry ── loads models once, warm-up, device check            │ │
│  └───────────────┬──────────────────────────────┬─────────────────────────────────┘ │
│                  │ SQL (psycopg)                │ HTTP / WS / MJPEG                 │
│  ┌───────────────▼──────────────┐   ┌───────────▼──────────────────────────────┐    │
│  │ PostgreSQL 16 (Docker) :5432 │   │ React + TS frontend                      │    │
│  │ volume: kst_pgdata           │   │ dev: Vite :5173 · prod: served by FastAPI│    │
│  └──────────────────────────────┘   └──────────────────────────────────────────┘    │
│  data/crops/  vehicle crop images (path stored in Postgres)                         │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

### Threads inside the backend (same idea as today, without Streamlit)

```
capture thread (per run)   → newest decoded frame
inference thread (per run) → GPU pipeline → overlay → JPEG → Snapshot (latest only)
db-writer thread (1)       → takes sighting records from a queue, writes to Postgres
asyncio event loop         → HTTP, WebSocket and MJPEG: only READS the latest Snapshot
```

Rules:

- The event loop never runs a model. Inference stays in threads; single-photo analysis uses
  `run_in_threadpool`.
- The inference thread never waits on the database. It drops records into a queue, and the
  db-writer batches them. Today every analysis commits on its own, which stalls the GPU loop.
- Slow clients never slow inference. They always receive the **latest** Snapshot and skip
  older ones.
- Uvicorn runs with `--workers 1`. More workers would load the models again (VRAM) and
  split the run state.

## 2. Repository layout (target)

```
kst/                          AI core, reused (see section 6 for the changes)
backend/
  pyproject.toml / requirements.txt   fastapi, uvicorn[standard], sqlalchemy, psycopg[binary],
                                      alembic, pydantic-settings, python-multipart, httpx
  alembic.ini
  migrations/                 Alembic revisions
  app/
    main.py                   FastAPI app, lifespan (load models, start db-writer), CORS, static
    settings.py               pydantic-settings: DATABASE_URL, STREAMER_API, KST_DEVICE, ...
    api/
      system.py               /api/health, /api/system
      sources.py              /api/sources (Streamer streams, webcams, uploads)
      runs.py                 /api/runs CRUD, MJPEG, WebSocket
      photo.py                /api/photo
      sightings.py            search, records, crops, CSV export, delete
    services/
      models.py               ModelRegistry (detector, analyzer, warm-up, device status)
      runs.py                 RunManager (start / stop / list LiveRunners)
      db_writer.py            queue + batching thread
      streamer_client.py      client for the Streamer API (Laptop S)
    db/
      engine.py               SQLAlchemy engine / session
      models.py               ORM tables (section 4)
      repo.py                 queries: search (pg_trgm), list, export
    schemas.py                Pydantic request / response models (= the OpenAPI contract)
frontend/
  package.json, vite.config.ts, tsconfig.json, tailwind.config.ts
  src/
    api/client.ts             fetch wrapper + types generated from OpenAPI
    api/hooks.ts              TanStack Query hooks
    lib/useRunSocket.ts       WebSocket hook (auto-reconnect)
    pages/LivePage.tsx
    pages/PhotoPage.tsx
    pages/SearchPage.tsx
    pages/RecordsPage.tsx
    pages/SystemPage.tsx      (was the "Models" tab)
    components/               VideoPanel, StatsBar, ZoneTable, SourcePicker, DeviceBadge, ...
docker-compose.yml            postgres (+ optional pgadmin)
.env.example                  DATABASE_URL, POSTGRES_*, STREAMER_API, KST_DEVICE (no secrets)
start.ps1                     one command: Postgres, migrations, UI build, backend
```

## 3. Backend API (FastAPI)

All routes are under `/api`. The OpenAPI schema at `/api/openapi.json` is the contract;
frontend types are generated from it.

### 3.1 System

| Method | Path | Returns |
|---|---|---|
| GET | `/api/health` | `{status, db: up/down, models_loaded, streamer: up/down}` |
| GET | `/api/system` | PyTorch device summary, ONNX status (verified CUDA / CPU + reason), GPU name and VRAM, model list with classes and providers, config thresholds |

### 3.2 Sources

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/sources` | Available inputs: Streamer streams (from Laptop S `GET /streams`, with `ready`), webcams by index, uploaded videos, demo video |
| POST | `/api/uploads` | Upload a video file (multipart) → `{upload_id, filename, frames, fps}` |

### 3.3 Runs (live monitoring)

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/runs` | Start: `{source: {type: "streamer" \| "rtsp" \| "webcam" \| "upload" \| "demo", ref}, vehicle_conf, plate_conf, skip}` → `{run_id, camera_id}`. Returns at once; connecting happens in the background |
| GET | `/api/runs` | Active and recent runs |
| GET | `/api/runs/{id}` | Status (`connecting` / `running` / `reconnecting` / `finished` / `error`), counts, FPS, inference ms, frame age, dropped frames, error text |
| PATCH | `/api/runs/{id}` | Change `vehicle_conf` / `plate_conf` while running |
| DELETE | `/api/runs/{id}` | Stop → final summary |
| GET | `/api/runs/{id}/video.mjpg` | Annotated frames as MJPEG (`multipart/x-mixed-replace`), latest frame only, capped at 20 fps |
| GET | `/api/runs/{id}/frame.jpg` | Single latest annotated frame (thumbnails, fallback) |
| WS | `/api/runs/{id}/events` | JSON pushed about 5×/s: `{status, frame_no, fps, infer_ms, frame_age_ms, dropped, in_frame, counts, type_counts}`, plus `zone_row` events when a vehicle row changes |

Why MJPEG for the video: an `<img src=".../video.mjpg">` plays it with no player code. The
server always sends the newest frame, so the browser never lags behind, and the frames are
already JPEGs today (`kst/live.py`). A WebRTC raw-video pane from MediaMTX is an optional
extra (Phase 6).

### 3.4 Photo check

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/photo` | Multipart image → `{detections: [{box, type, conf, plate, plate_conf, color, shape}], annotated_jpeg_url, whole_image_fallback: bool}` |

### 3.5 Sightings (search and records)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/sightings` | Query: `plate`, `strictness`, `types[]`, `colors[]`, `camera_id`, `run_id`, `from`, `to`, `page`, `page_size`, `sort` → paged results with `match` score |
| GET | `/api/sightings/{id}` | One sighting |
| GET | `/api/sightings/{id}/crop.jpg` | Best crop image |
| GET | `/api/sightings/export.csv` | CSV of the current filter (streamed) |
| DELETE | `/api/sightings` | Delete all (body `{confirm: "DELETE"}`) |

Errors: `404` unknown id, `409` a run is already active for that source, `422` validation,
`503` database or Streamer unavailable. All errors share one JSON shape: `{error, detail}`.

## 4. Database (PostgreSQL 16 in Docker)

### 4.1 docker-compose.yml (planned)

```yaml
services:
  db:
    image: postgres:16
    container_name: kst-postgres
    restart: unless-stopped
    environment:
      POSTGRES_DB: kst
      POSTGRES_USER: ${POSTGRES_USER}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
    ports: ["127.0.0.1:5432:5432"]          # local only
    volumes: [kst_pgdata:/var/lib/postgresql/data]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER} -d kst"]
      interval: 5s
      retries: 10
  pgadmin:                                  # optional, dev only
    image: dpage/pgadmin4
    profiles: ["tools"]
    ports: ["127.0.0.1:5050:80"]
    environment:
      PGADMIN_DEFAULT_EMAIL: ${PGADMIN_EMAIL}
      PGADMIN_DEFAULT_PASSWORD: ${PGADMIN_PASSWORD}
volumes:
  kst_pgdata:
```

Secrets live in `.env` (already in `.gitignore`); `.env.example` is committed with
placeholders.
`DATABASE_URL=postgresql+psycopg://<user>:<pass>@127.0.0.1:5432/kst`

### 4.2 Schema (Alembic migration 001)

```
runs
  id            uuid PK
  camera_id     text            e.g. KHI-RTSP-01
  source_type   text            streamer | rtsp | webcam | upload | demo
  source_ref    text            stream name / URL without password / filename
  started_at    timestamptz
  ended_at      timestamptz null
  end_reason    text null
  device        text            e.g. "cuda:0 FP16" / "cpu"
  settings      jsonb           conf thresholds, skip, zone

sightings                       one row per tracked vehicle per run (as today)
  id            bigserial PK
  run_id        uuid FK → runs(id) ON DELETE CASCADE
  track_id      int
  vehicle_type  text
  det_conf      real
  plate_text    text null
  plate_norm    text null       A-Z0-9 only
  plate_fuzzy   text null       plate_norm with O→0, B→8, S→5, I/L→1, Z→2, G→6, Q/D→0
  plate_conf    real null
  color         text null
  color_conf    real null
  shape         text null
  crop_path     text null       relative to data/crops
  first_seen    timestamptz
  last_seen     timestamptz
  UNIQUE (run_id, track_id)

indexes
  sightings(last_seen DESC)
  sightings(vehicle_type), sightings(color)
  GIN (plate_fuzzy gin_trgm_ops)      -- CREATE EXTENSION pg_trgm
```

- **Plate search:** partial match with `plate_fuzzy ILIKE '%q%'`, ranked with
  `similarity(plate_fuzzy, q) >= strictness` via `pg_trgm`. This replaces the Python
  `SequenceMatcher` loop over every row.
- **Upserts:** `INSERT ... ON CONFLICT (run_id, track_id) DO UPDATE`, with the same merge
  rules as the current SQLite (`COALESCE` new values, `MAX` confidence).
- **Crops** stay as files under `data/crops/`, served by `/api/sightings/{id}/crop.jpg`.
  Object storage (MinIO) is out of scope.
- **Old SQLite data:** a one-off script `backend/scripts/import_sqlite.py` copies
  `data/traffic_records.sqlite3` into Postgres (optional).

## 5. Frontend (React + TypeScript)

| Page | Replaces | Contents |
|---|---|---|
| **Live** | Live monitor tab | Source picker (Streamer streams with a ready dot, RTSP URL, webcam, upload, demo), Start / Stop, confidence sliders (PATCH while running), `<img>` MJPEG view, stats bar (FPS, inference ms, frame age, dropped, device badge), status banner (connecting / reconnecting / error text), live reading-zone table, final summary + bar chart after Stop |
| **Photo** | Photo check tab | Drag-and-drop image → annotated image + detection cards |
| **Search** | Search tab | Plate box (partial), strictness slider, type / colour multi-select, date range → result cards with crop thumbnail |
| **Records** | Records tab | Paged, sortable table; CSV export; "delete all" with typed confirmation |
| **System** | Models tab | PyTorch device, ONNX status, GPU, models + classes + providers, health of DB / Streamer |

Technical choices:

- **State:** TanStack Query for REST (cache, refetch). `useRunSocket` for live events, with
  reconnect and backoff. The live table is kept in a `Map<track_id, row>` updated from
  `zone_row` events.
- **Types:** `openapi-typescript` generates `src/api/types.ts` from `/api/openapi.json`. No
  hand-written API types.
- **Dev:** Vite proxies `/api` (including WebSocket) to `http://127.0.0.1:8080`, so there is
  no CORS in dev.
- **Prod / demo:** `npm run build`; FastAPI serves `frontend/dist` at `/`. One port (8080),
  one process to start.
- Tables use TanStack Table; charts use Recharts.

## 6. Changes to `kst/` (the AI core)

| File | Change |
|---|---|
| `kst/database.py` | Replaced by `backend/app/db/*`. The pipeline no longer talks to a DB connection |
| `kst/pipeline.py` | Takes a **sink** (`on_sighting(record)`) instead of a sqlite connection. The backend's sink puts the record on the db-writer queue. `run_id` is the UUID of the `runs` row |
| `kst/live.py` | Snapshot gains `frame_age_ms`, `receive_fps`, `dropped`, and "changed zone rows since the last snapshot" for WebSocket deltas. No Streamlit dependency (already true) |
| `kst/stream.py` | Low-latency FFmpeg options, stale-frame watchdog (3 s), stats (as in the streaming plan). Hardware decode stays off |
| `kst/device.py`, `vehicle_detection.py`, `plate_reading.py`, `vehicle_analysis.py`, `tracking.py`, `appearance.py`, `image_utils.py`, `overlay.py` | Unchanged |
| `kst/config.py` | Runtime settings (DB URL, Streamer URL) move to `backend/app/settings.py`; model and threshold constants stay |

## 7. Phases and acceptance

| Phase | Work | Done when |
|---|---|---|
| **0. Database** | `docker-compose.yml`, `.env.example`, Alembic setup, migration 001 (`pg_trgm`, tables, indexes) | `docker compose up -d db` healthy; `alembic upgrade head` creates the schema; data survives `docker compose down` / `up` |
| **1. Backend core** | Settings, ModelRegistry (load + warm-up at startup), `/api/health`, `/api/system`, `/api/photo`, sightings search / export / delete, db-writer thread, `kst.pipeline` sink | `/api/system` shows `cuda:0` + ONNX `CUDA` on the Omen; `/api/photo` returns detections; search with `pg_trgm` finds `BKA 492` when given `8KA492` |
| **2. Live runs** | RunManager, `POST/GET/PATCH/DELETE /api/runs`, MJPEG, WebSocket, sources (incl. Streamer client), uploads | Demo video and Streamer RTSP both run; MJPEG shows annotated frames; WebSocket pushes stats; Stop returns a summary; closing all clients for 30 s stops the run and frees the GPU |
| **3. Frontend** | Vite app, generated types, the five pages | Every Streamlit feature is reachable in the React UI (checklist in section 8) |
| **4. Streamer integration** | Laptop S MediaMTX setup (section 9) + `/api/sources` lists its streams with `ready` | Picking `cctv` in the UI starts a run; killing FFmpeg on Laptop S → status "reconnecting" → resumes by itself |
| **5. Parity + cutover** | Side-by-side check against Streamlit, SQLite import script, README update, delete `app.py` + Streamlit from requirements | Checklist passes on the Omen; one command starts the app |
| **6. Optional** | WebRTC raw pane, boxes drawn on a canvas over raw video, multi-camera, auth | Later decision |

## 8. Parity checklist (Streamlit → React)

- [ ] Sources: webcam index, RTSP URL, upload video, demo video, **Streamer list** (new)
- [ ] Frame skip for files; newest frame for live sources
- [ ] Vehicle / plate confidence sliders, applied while running
- [ ] Annotated video with the reading zone, boxes, plate boxes, counts
- [ ] Metrics: in frame, zone vehicles, read in zone, type counts, FPS, inference ms
- [ ] Live reading-zone table; final table + bar chart after Stop
- [ ] Connection status and clear error text (unreachable host vs. stream not publishing)
- [ ] Photo check with the whole-image fallback
- [ ] Search: partial plate, strictness, O/0 B/8 S/5 tolerance, type / colour filters, crops
- [ ] Records table, CSV download, delete all
- [ ] System page: device, ONNX verified status, models, classes, providers
- [ ] `KST_DEVICE=cpu` still works end to end

## 9. Streamer (Laptop S), unchanged from the streaming plan

- Convert the recording once to camera-like H.264 (25 fps, no B-frames, keyframe every
  1 s, no audio).
- MediaMTX serves it with `ffmpeg -re -stream_loop -1 -fflags +genpts -c copy`, started and
  restarted by MediaMTX (`runOnInit`, `runOnInitRestart: yes`). RTSP over TCP on `:8554`.
- A small Streamer API (`:8000`): `GET /streams` → `{name, ready, rtsp_url, webrtc_url}`.
- Firewall on Laptop S: TCP 8554 / 8889 / 8000, UDP 8189, Private network profile. Reserved
  IP on the router.
- KST backend setting: `STREAMER_API=http://<laptop-S-ip>:8000`.

## 10. Running it on the Omen (target state)

```powershell
# one-time
docker compose up -d db
cd backend; alembic upgrade head; cd ..
cd frontend; npm ci; npm run build; cd ..

# every time
docker compose up -d db
.\venv\Scripts\Activate.ps1
uvicorn backend.app.main:app --host 0.0.0.0 --port 8080 --workers 1
# open http://localhost:8080   (dev UI instead: cd frontend; npm run dev → http://localhost:5173)
```

Prerequisites on the Omen:

- Docker Desktop (WSL2 backend)
- Node.js 20 LTS
- Python venv with `requirements.txt`, `requirements-gpu.txt` and `backend/requirements.txt`
- NVIDIA driver with CUDA 13 support

## 11. Risks

| Risk | Mitigation |
|---|---|
| Two Uvicorn workers load the models twice (8 GB VRAM) | Enforce `--workers 1`; document it; check at startup |
| Inference blocked by DB writes | db-writer queue + batched upserts; a full queue drops the oldest pending record, never blocks |
| Slow browser / Wi-Fi delays frames | MJPEG and WebSocket send only the latest data; no per-client queue growth |
| Docker Desktop not running → backend can't start | Backend starts anyway; `/api/health` says `db: down`; Live works, saving is retried |
| Postgres port exposed on the LAN | Bound to `127.0.0.1` only |
| GPU inside Docker on Windows is complex | Backend runs natively; only Postgres in Docker |
| Plate search behaviour changes vs SQLite (SequenceMatcher vs pg_trgm) | Same confusion mapping; tune the strictness default against a test set of plates |
| Losing a Streamlit feature in the rewrite | Section 8 checklist; keep `app.py` until Phase 5 |

## 12. Out of scope (for now)

- User accounts / login, HTTPS, internet exposure
- Multiple cameras analysed at the same time (the RunManager is designed for it; the UI
  shows one run)
- Recording video, object storage for crops
- Running the backend in Docker with GPU passthrough

## 13. As built: differences from the plan

| Topic | Plan | As built, and why |
|---|---|---|
| Plate search score | `pg_trgm` similarity | Partial match (`LIKE '%q%'` on `plate_fuzzy`, GIN trigram index) scores 1.0; otherwise the best of `pg_trgm` similarity and a Levenshtein ratio (`fuzzystrmatch`). Trigram similarity alone scores one wrong character in a 6-character plate at ~0.56, below the old 0.6 default, so the strictness slider would have behaved differently from SequenceMatcher |
| WebSocket deltas | Snapshot carries "rows changed since the last snapshot" | Each zone row carries `version` (frame of its last change); each WebSocket client sends rows newer than what it already sent. Robust when a client skips snapshots |
| Postgres port | 5432 | Configurable with `POSTGRES_PORT`. The development PC already runs a native PostgreSQL 16 on 5432, so its `.env` uses 5433 |
| Tailwind | v3 + `tailwind.config.ts` | Tailwind v4 (`@tailwindcss/vite`, theme in `src/index.css`) |
| shadcn/ui | CLI-generated components | Same primitives written by hand in `src/components/ui/index.tsx` (Radix slider / dialog / slot + cva) |
| Recharts | — | v3 (v2 is end of life) |
| Photo check | results not specified | Saved as sightings (camera `KHI-PHOTO`, one `runs` row per photo, `source_type = photo`) like the Streamlit tab; `save=false` only looks |
| Process guard | "check at startup" | Lock file `data/.backend.lock`: a second backend process refuses to start |
| Stale-frame watchdog | 3 s | FFmpeg read timeout = 3 s (forces a reconnect); status "No new camera frame for 3 s" while waiting |
| Receive FPS | — | Frames counted over a sliding 2 s window (an average per frame jumped to 600+ during the burst after a reconnect) |
| MediaMTX | — | `moq: no`: v1.21 enables a MoQ listener on :8892 by default |
| Delete all | sightings | Also deletes the crop images of the deleted rows |

### Verified on the development PC (CPU only: no NVIDIA driver there)

- Phase 0: compose healthy on 5433, `alembic upgrade head` creates tables, extensions, indexes.
- Phase 1: `/api/system` reports the CPU fallback reasons; `/api/photo` returns detections;
  search `8KA492` finds `BKA 492` (pytest). SQLite import: 67 rows, idempotent.
- Phase 2: demo run → WebSocket stats + zone rows, MJPEG frames, PATCH, stop summary, rows +
  crops in Postgres; idle runs stop after 30 s; duplicate source → 409.
- Phase 3: all five pages render; production build served by FastAPI on :8080.
- Phase 4: MediaMTX 1.21.4 + Streamer API on the same PC; killing the FFmpeg publisher →
  `reconnecting` → `running` again by itself after ~8 s.
- Still to check on the HP Omen: `/api/system` shows `cuda:0` FP16 and ONNX `CUDA (verified)`,
  and two physical laptops on the LAN.
