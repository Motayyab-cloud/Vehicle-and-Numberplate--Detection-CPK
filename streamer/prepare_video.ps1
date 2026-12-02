# Convert a recording ONCE into camera-like H.264, so MediaMTX can loop it with -c copy:
# 25 fps, no B-frames, a keyframe every 1 s (fast join / reconnect), no audio.
#
#   .\prepare_video.ps1 -In D:\recordings\traffic.mp4            # -> videos\cctv.mp4
#   .\prepare_video.ps1 -In clip.mov -Out videos\junction.mp4
param(
    [Parameter(Mandatory = $true)][string]$In,
    [string]$Out = "videos\cctv.mp4",
    [int]$Width = 1280
)
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force (Split-Path $Out) | Out-Null
ffmpeg -hide_banner -y -i $In -an `
    -vf "fps=25,scale='min($Width,iw)':-2" `
    -c:v libx264 -preset veryfast -tune zerolatency -profile:v main -pix_fmt yuv420p `
    -bf 0 -g 25 -keyint_min 25 -sc_threshold 0 -b:v 3M -maxrate 3M -bufsize 3M `
    -movflags +faststart $Out
if ($LASTEXITCODE -ne 0) { throw "ffmpeg failed ($LASTEXITCODE)" }
Write-Host "Wrote $Out"
