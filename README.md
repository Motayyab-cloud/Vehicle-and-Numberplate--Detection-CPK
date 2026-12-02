# Karachi Smart Traffic AI (KST): web app

Live vehicle monitoring: detect → track → reading zone → plate + colour + shape → vote →
save. React UI, FastAPI backend that runs the models on the GPU, PostgreSQL in Docker.
Design and decisions: [docs/implementation.md](docs/implementation.md).
**Setting up the GPU laptop (HP Omen / RTX 5060): see [README-GPU.md](README-GPU.md).**

```
Laptop S (streamer/)  ── RTSP :8554 / Streamer API :8000 ──►  Laptop K (this repo)
                                                              FastAPI :8080 ── models on cuda:0
                                                              ├─ React UI (served at /)
                                                              └─ PostgreSQL 16 in Docker
```

| Folder | What |
|---|---|
| `kst/` | AI core (detector, plates, tracking, reading zone, live runner). No UI, no DB |
| `backend/` | FastAPI app, db-writer, Alembic migrations, scripts, tests |
| `frontend/` | React + TypeScript (Vite, Tailwind, TanStack Query / Table, Recharts) |
| `streamer/` | MediaMTX kit for Laptop S (the looped-video "camera") |
| `data/` | crops, uploaded videos, old SQLite DB (git-ignored) |

Model files in the project root (git-ignored): `yollo-world.pt` (vehicle detector),
`plateReader.pt` (optional two-wheeler pass), `vehicle_det_fp16.onnx` (older, faster
detector), `member1_outputs.zip` (demo video). The plate models download on first run.

## Setup (once)

Prerequisites: Python 3.11, Node.js 20+, Docker Desktop (WSL2), NVIDIA driver with CUDA 13
support (R580+) for the GPU.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r backend\requirements.txt
# GPU (HP Omen / RTX 5060): swap in the CUDA builds, see the top of requirements-gpu.txt
pip uninstall -y torch torchvision onnxruntime
pip install -r requirements-gpu.txt
python -m kst.device            # must say "GPU ... RTX 5060" and CUDAExecutionProvider

copy .env.example .env          # then set POSTGRES_PASSWORD and the same password in DATABASE_URL
cd frontend; npm ci; cd ..

# optional: copy the old Streamlit records (data\traffic_records.sqlite3) into Postgres
docker compose up -d db; cd backend; alembic upgrade head; cd ..
python -m backend.scripts.import_sqlite
```

If a native PostgreSQL already uses port 5432, set `POSTGRES_PORT=5433` in `.env` and use
`:5433` in `DATABASE_URL`.

## Run

```powershell
.\start.ps1          # Postgres + migrations + UI build (first time) + backend → http://localhost:8080
.\start.ps1 -Rebuild # after frontend changes
.\start.ps1 -Lan     # let other PCs on the LAN open the UI
```

Always one backend process (`--workers 1`): the models live once in GPU memory. A second
process refuses to start.

### Development

```powershell
uvicorn backend.app.main:app --port 8080 --reload --workers 1    # backend
cd frontend; npm run dev                                         # UI with hot reload → http://localhost:5173
```

Vite proxies `/api` (REST, MJPEG and WebSocket) to :8080, so no CORS setup is needed.
After changing API models: `cd frontend; npm run gen:api` (with the venv active) regenerates
`src/api/types.ts` from the OpenAPI schema. API docs: http://localhost:8080/api/docs.

Tests (need the Docker Postgres; they use a separate `kst_test` database):

```powershell
python -m pytest backend\tests
```

## Settings (`.env`)

| Variable | Meaning |
|---|---|
| `DATABASE_URL` | `postgresql+psycopg://kst:<password>@127.0.0.1:5432/kst` |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_PORT` | Used by `docker-compose.yml` |
| `STREAMER_API` | Laptop S, e.g. `http://192.168.1.60:8000`; empty = no Streamer tab |
| `KST_DEVICE` | empty = GPU if usable, `cpu` = force CPU, `cuda:1` = another GPU |

Thresholds and model files: `kst/config.py`.

## Pages

- **Live**: Streamer stream / RTSP URL / webcam / uploaded video / demo; Start / Stop;
  confidence sliders (applied while running); annotated MJPEG video; FPS, inference time,
  source FPS, frame age, dropped frames; live reading-zone table; summary + chart after Stop.
  A run nobody watches for 30 s stops itself and frees the GPU.
- **Photo**: drop an image, see boxes, plate, colour, shape.
- **Search**: partial plate (O/0, B/8, S/5 … treated alike), strictness, type / colour /
  date filters, crop thumbnails.
- **Records**: sortable, paged table; CSV export; delete all (type `DELETE`).
- **System**: PyTorch / ONNX device (verified), GPU, models, health of DB / Streamer / db-writer.

## Streamer (Laptop S)

See [streamer/README.md](streamer/README.md).
