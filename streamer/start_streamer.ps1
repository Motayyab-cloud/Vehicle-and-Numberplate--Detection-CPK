# Start the Streamer on Laptop S: MediaMTX (RTSP :8554) + Streamer API (:8000).
# Needs: mediamtx.exe in this folder (or on PATH), ffmpeg on PATH, Python with
# requirements.txt installed, and videos\cctv.mp4 (prepare_video.ps1).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$mtx = if (Test-Path .\mediamtx.exe) { (Resolve-Path .\mediamtx.exe).Path } else { (Get-Command mediamtx).Source }
if (-not (Test-Path videos\cctv.mp4)) { throw "videos\cctv.mp4 is missing: run prepare_video.ps1 first" }

$m = Start-Process -FilePath $mtx -ArgumentList "mediamtx.yml" -WorkingDirectory $PSScriptRoot -PassThru -NoNewWindow
Write-Host "MediaMTX started (pid $($m.Id)). RTSP: rtsp://<this-ip>:8554/cctv"
try {
    python -m uvicorn streamer_api:app --host 0.0.0.0 --port 8000
} finally {
    Stop-Process -Id $m.Id -ErrorAction SilentlyContinue
}
