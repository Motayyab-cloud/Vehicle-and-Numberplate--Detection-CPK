# KST on the GPU laptop (HP Omen 16, RTX 5060)

Step-by-step setup and run of the KST web app on the NVIDIA laptop ("Laptop K").
The general README covers the architecture; this file is only about getting it running
on the GPU. Target result: the **System** page shows `cuda:0 FP16` and ONNX `CUDA (verified)`.

| | |
|---|---|
| GPU | GeForce RTX 5060 Laptop GPU, 8 GB (Blackwell, sm_120) → needs CUDA ≥ 12.8; we use CUDA 13.0 builds |
| CUDA device | `cuda:0` (Windows Task Manager may call it "GPU 1"; the Intel/AMD iGPU is "GPU 0") |
| Backend | runs natively on Windows (direct CUDA); only PostgreSQL runs in Docker |

---

## 1. Install the prerequisites (once)

1. **NVIDIA driver R580 or newer** (CUDA 13 support): GeForce Experience / NVIDIA App or
   nvidia.com. Check in PowerShell:
   ```powershell
   nvidia-smi
   ```
   The header must show `CUDA Version: 13.x` and the RTX 5060. No CUDA Toolkit install is
   needed: PyTorch and ONNX Runtime bring their own CUDA / cuDNN DLLs.
2. **Python 3.11** (64-bit) from python.org. Tick "Add python.exe to PATH".
3. **Node.js 20 LTS or newer**: `winget install OpenJS.NodeJS.LTS`
4. **Docker Desktop** with the WSL2 backend: `winget install Docker.DockerDesktop`, then
   start it once and finish its setup.
5. **Windows power settings**: plug the laptop in and use the *Performance* mode in OMEN
   Gaming Hub (on battery the GPU is throttled hard).
6. Optional, to make Windows prefer the RTX: *Settings → System → Display → Graphics →*
   add `python.exe` from the project's `.venv\Scripts` → *High performance*.

## 2. Copy the project (once)

Copy the whole `streamlit-live-stream` folder to the Omen (USB drive / network share), e.g.
to `C:\KST`. The model files are not in git, so make sure these are copied too:

```
yollo-world.pt          vehicle detector (140 MB)
plateReader.pt          optional two-wheeler model
vehicle_det_fp16.onnx   older, faster detector (optional)
member1_outputs.zip     demo video
data\                   old records, crops (optional)
```

Do **not** copy `.venv`, `frontend\node_modules` or `.env` from the other PC; they are
recreated below.

## 3. Python environment with the CUDA builds (once)

```powershell
cd C:\KST
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned

python -m pip install --upgrade pip
pip install -r requirements.txt -r backend\requirements.txt   # pulls CPU torch / onnxruntime first

# swap the CPU builds for the CUDA 13 builds
pip uninstall -y torch torchvision onnxruntime
pip install -r requirements-gpu.txt
```

`onnxruntime` and `onnxruntime-gpu` must never be installed together (the CPU one silently
wins). pip may warn that rapidocr / fast-alpr want `onnxruntime`; that warning is harmless.

**Check the GPU is really used** (this loads the plate models once; the first run downloads
them):

```powershell
python -m kst.device
```

Expected:

```
PyTorch      : GPU · NVIDIA GeForce RTX 5060 Laptop GPU (8.0 GB) · cuda:0 · FP16
ONNX Runtime : ['CUDAExecutionProvider', 'CPUExecutionProvider']
Plate models : {'plate detector': 'CUDA', 'plate OCR': 'CUDA', 'RapidOCR': 'CUDA'}
ONNX status  : CUDA
```

If it says CPU, see *Troubleshooting* below before continuing.

## 4. Settings: `.env` (once)

```powershell
copy .env.example .env
notepad .env
```

Set a real password in **both** places, and leave `KST_DEVICE` empty (= use the GPU):

```ini
POSTGRES_USER=kst
POSTGRES_PASSWORD=<a-strong-password>
POSTGRES_PORT=5432
DATABASE_URL=postgresql+psycopg://kst:<a-strong-password>@127.0.0.1:5432/kst
STREAMER_API=http://<laptop-S-ip>:8000
KST_DEVICE=
```

- Check whether something already uses port 5432:
  `Get-NetTCPConnection -LocalPort 5432 -State Listen`. If it does (e.g. a native PostgreSQL),
  use `5433` in both `POSTGRES_PORT` and `DATABASE_URL`.
- Leave `STREAMER_API` empty until Laptop S is set up (see `streamer\README.md`).
- Use letters and digits in the password, or URL-encode special characters in `DATABASE_URL`
  (`@` → `%40`).

## 5. Database and UI (once)

```powershell
docker compose up -d db
cd backend; python -m alembic upgrade head; cd ..

# optional: old Streamlit records (data\traffic_records.sqlite3) -> Postgres
python -m backend.scripts.import_sqlite

cd frontend; npm ci; npm run build; cd ..
```

## 6. Run (every time)

1. Start **Docker Desktop**.
2. In PowerShell:
   ```powershell
   cd C:\KST
   .\start.ps1            # only this laptop can open the UI
   .\start.ps1 -Lan       # other PCs on the LAN can open it too (see step 8)
   ```
3. Wait for `models ready in … s` (a few seconds on the GPU, after the first time).
4. Open **http://localhost:8080**.
5. Stop with `Ctrl+C`. `docker compose down` stops Postgres (the data is kept).

## 7. Check that the GPU is used

- **System** page:
  - PyTorch: `GPU · NVIDIA GeForce RTX 5060 Laptop GPU (8.0 GB) · cuda:0 · FP16`
  - ONNX Runtime: `CUDA` with a green **verified** badge
  - Models: plate detector / OCR / RapidOCR → `CUDA`
- The top-right badge is green: `RTX 5060 · cuda:0 FP16 · ONNX CUDA`.
- **Live → Demo → Start**: inference should be tens of milliseconds per frame, not seconds.
  On the GPU the default for video files is to analyse **every** frame (skip = 0).
- `nvidia-smi` while a run is active: `python.exe` is listed using about 1.5–3 GB of VRAM.
  Task Manager → Performance → **GPU 1** (the RTX) shows the load, not GPU 0.

## 8. Using it from other PCs (optional)

`.\start.ps1 -Lan` listens on all interfaces. Allow the port once (PowerShell as
Administrator), on the Private profile only:

```powershell
New-NetFirewallRule -DisplayName "KST web app" -Direction Inbound -Protocol TCP -LocalPort 8080 -Action Allow -Profile Private
```

Then open `http://<omen-ip>:8080` from the other PC. Postgres stays bound to `127.0.0.1`.
There is no login: only do this on a trusted network.

## 9. Connect the Streamer (Laptop S)

1. Set up Laptop S with `streamer\README.md` and start it there with `.\start_streamer.ps1`.
2. From the Omen: `curl http://<laptop-S-ip>:8000/streams` → `cctv` with `"ready": true`.
3. Put `STREAMER_API=http://<laptop-S-ip>:8000` in `.env` and restart `.\start.ps1`.
4. **Live → Streamer → cctv → Start**. Stopping FFmpeg on Laptop S shows *Reconnecting* and
   the run resumes by itself.

## Rules for the GPU laptop

- **One backend process only** (`--workers 1`, which `start.ps1` uses). The models live once
  in the 8 GB of VRAM; a second process is refused with
  *"Another KST backend process already holds the models"*.
- A live run that nobody watches for 30 s stops itself and frees the GPU.
- `KST_DEVICE=cpu` in `.env` forces CPU (for comparison); `KST_DEVICE=cuda:1` would pick
  another NVIDIA GPU (not needed on the Omen).

## Troubleshooting

| What you see | Cause and fix |
|---|---|
| `PyTorch is a CPU-only build` | CPU torch is still installed: repeat the `pip uninstall` + `pip install -r requirements-gpu.txt` step |
| `CUDA not available (driver / GPU?)` | Old driver: install R580+, reboot, check `nvidia-smi` |
| `CUDA failed: ... no kernel image is available` | torch build without RTX 50-series (sm_120) support: use the cu130 builds from `requirements-gpu.txt` |
| ONNX `CPU (onnxruntime is the CPU build ...)` | Both onnxruntime packages installed: `pip uninstall -y onnxruntime onnxruntime-gpu`, then `pip install -r requirements-gpu.txt` |
| ONNX `CUDA session fell back to CPU` (yellow warning on System) | CUDA/cuDNN DLLs did not load. Run with `$env:KST_ORT_LOG="1"; .\start.ps1` to see ONNX Runtime's messages; reinstall `onnxruntime-gpu[cuda,cudnn]` |
| `CUDA out of memory` | Another program uses the VRAM (games, other Python): close it. Don't run two backends |
| `docker compose` fails / `db: down` on System | Docker Desktop is not running, or the port is taken (see step 4) |
| `password authentication failed for user "kst"` | Password in `DATABASE_URL` ≠ `POSTGRES_PASSWORD`, or another Postgres answers on that port. If you changed the password after the first start: `docker compose down -v` (**deletes the DB data**) and start again |
| Low FPS on battery | Plug in; OMEN Gaming Hub → Performance mode |
| Streamer tab: "not reachable" | Laptop S firewall / network not *Private* / wrong IP in `STREAMER_API` |
