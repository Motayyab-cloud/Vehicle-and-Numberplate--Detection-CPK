# Streamer (Laptop S)

Turns a second laptop into an RTSP "camera" that loops a recorded video, plus a tiny API
that tells the KST laptop which streams exist and whether they are live.

```
videos\cctv.mp4 ─► FFmpeg (started + restarted by MediaMTX) ─► MediaMTX ─► rtsp://<ip>:8554/cctv
                                                                  └─ API 127.0.0.1:9997 ◄─ streamer_api.py :8000  GET /streams
```

## One-time setup on Laptop S

1. Copy this `streamer\` folder to Laptop S.
2. Download MediaMTX (Windows amd64) from github.com/bluenviron/mediamtx/releases and put
   `mediamtx.exe` in this folder. Tested with v1.21.4.
3. Install FFmpeg (`winget install Gyan.FFmpeg`) and check `ffmpeg -version` shows a
   current build. An old `ffmpeg.exe` earlier on PATH (e.g. from a Python package) will
   fail with `Unrecognized option 'hide_banner'`.
4. Python 3.11+: `python -m pip install -r requirements.txt`
5. Convert the recording once (25 fps, no B-frames, keyframe every 1 s, no audio):
   `.\prepare_video.ps1 -In D:\path\to\recording.mp4` → `videos\cctv.mp4`
6. As Administrator: `.\firewall.ps1` (TCP 8554 / 8889 / 8000, UDP 8189, **Private** profile
   only). Set the network connection to *Private* in Windows settings.
7. Reserve Laptop S's IP on the router (DHCP reservation), so the URL never changes.

## Every time

```powershell
.\start_streamer.ps1
```

Check from the KST laptop: `curl http://<laptop-S-ip>:8000/streams` →
`[{"name":"cctv","ready":true,"rtsp_url":"rtsp://<ip>:8554/cctv",...}]`

On the KST laptop, set `STREAMER_API=http://<laptop-S-ip>:8000` in `.env` and restart the
backend. The Live page's **Streamer** tab then lists `cctv` with a green dot.

## More cameras

Add a path per video in `mediamtx.yml` (a commented example is there) and prepare its
video with `prepare_video.ps1 -In ... -Out videos\<name>.mp4`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ready: false` | FFmpeg is not publishing: check the MediaMTX console, the video path, `ffmpeg -version` |
| KST says "Nothing is reachable at <ip>:8554" | Firewall / network profile not Private / wrong IP |
| Stream opens but stutters on Wi-Fi | Lower the bitrate: `prepare_video.ps1 -Width 960` |
