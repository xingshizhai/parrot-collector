# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**Parrot Collector** is an audio/video data collection and analysis platform for parrot sound recognition. Two parallel tracks:

1. **ESP32-S3-BOX-3 firmware** — parrot sound recording with real-time WiFi streaming (extends parrot-buddy project)
2. **RK3568 + USB camera** — AV data collection station with H.264 video (MPP hardware encoder) + PCM audio streaming to PC

License: GPL-3.0

## Architecture

### RK3568 Collector (C)

```
src/rk_collector/
  main.c              — Entry: 3-thread model (video + audio + ws_send)
  video_capture.c     — V4L2 capture (NV12/YUYV) → MPP H.264 hardware encoder
  audio_capture.c     — ALSA PCM capture (USB mic or I2S)
  ws_client.c         — libwebsockets client → PC WebSocket server
  mpp_encoder.c/h     — Rockchip MPP encoder wrapper
  protocol.c/h        — PARROT binary frame protocol
  ws_queue.c/h        — Thread-safe queue for WS send thread
  config.c/h          — CLI argument parsing
```

### PC Receiver (Python)

```
src/pc_collector/
  __main__.py         — Entry: starts WS + HTTP servers
  ws_server.py        — WebSocket server (:8765), frame routing
  recorder.py         — FFmpeg MP4 mux + WAV recording
  protocol.py         — PARROT protocol parser (matches rk_collector)
  http_server.py      — Web monitoring UI (:8766)
  web_ui/             — Frontend: index.html, style.css, app.js
  config.py           — CLI arguments
```

### Tools

```
tools/
  common/db.py        — SQLite database (sessions, segments, labels)
  analyze/            — Audio/video feature extraction + timeline sync
  train/              — Dataset preparation + model training + LLM classification
```

## Build Commands

### RK3568 Collector (on-device or cross-compile)
```bash
sudo apt install libwebsockets-dev libasound2-dev librockchip-mpp-dev cmake build-essential
mkdir build && cd build
cmake ..
make -j4
```

### RK3568 Deploy (one-command install)
```bash
./deploy/install.sh --ws-host PC_IP --ws-port 8765
# Installs to /opt/rk-collector, enables systemd service
```

### PC Receiver (Python — Windows/macOS/Linux)
```bash
pip install -r requirements.txt
python -m src.pc_collector --ws-port 8765 --http-port 8766 --output ./recordings
```

On Windows, ensure FFmpeg is installed (`choco install ffmpeg` or `scoop install ffmpeg`).
See `docs/windows-setup.md` for detailed Windows setup.

## Key Technical Decisions

- **Video**: MPP hardware H.264 encoding on RK3568, ~5% CPU vs ~60% on Pi 2B
- **Audio**: ALSA PCM capture, 32kHz/16bit/stereo (C920 USB mic native rate)
- **Protocol**: PARROT v1 binary frames (video/audio) + JSON text frames (bidirectional control)
- **Ports**: rk_collector connects to 8765 (WS), PC serves 8766 (HTTP)
- **Frame format**: NV12 preferred for MPP encoder (YUYV supported with --fmt yuyv)
- **Control**: PC Web UI can start/stop capture and change config remotely via JSON over WebSocket
- **Deployment**: `deploy/install.sh` one-command install with systemd auto-start on RK3568

## Implementation Status

- [x] RK3568 C collector: MPP H.264 hardware encoding, bidirectional control
- [x] PC Python receiver: WS server + HTTP monitoring UI + FFmpeg recording (Windows/macOS/Linux)
- [x] Web UI: Start/Stop capture buttons, config panel, device status display
- [x] Deployment: `deploy/install.sh` one-command install with systemd auto-start
- [x] Analysis tools: audio features, segmentation, classification, timeline sync
- [x] Training tools: dataset prep, CNN training, LLM-assisted labeling
- [ ] RK3568 hardware testing (requires MPP SDK environment)
- [ ] ESP32-S3-BOX-3 firmware (Phase 1 plan in `docs/plans/`)
