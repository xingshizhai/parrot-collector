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

### Phase 3 Web UI（React + web-backend :8000）

- **`web/dist` 被 `.gitignore`，`git pull` 不会带上最新前端。** `services/web_backend/main.py` 只从 `web/dist` 提供静态页；若只重启 Python 而不构建，界面会停留在旧 bundle（例如缺少「采集」「媒体库」菜单）。
- **每次拉代码或改过 `web/src` 后** 必须构建一次：
  ```bash
  ./scripts/build-web.sh
  # 或：cd web && npm ci && npm run build
  ```
- **一键本机依赖 + 构建**（可选 systemd 重启）：`./scripts/deploy-pc.sh`
- **正式安装**：`deploy/install-pc.sh` 已包含 `[2/5] build-web`（可用 `SKIP_WEB_BUILD=1` 跳过，不推荐）。

## Key Technical Decisions

- **Video**: MPP hardware H.264 encoding on RK3568, ~5% CPU vs ~60% on Pi 2B
- **Audio+Video**: FFmpeg on RK3568 (h264_v4l2m2m + ALSA) → MPEG-TS → PARROT MEDIA frame (0x03)
- **Protocol**: PARROT v1 — MEDIA(0x03) for MPEG-TS + CONTROL(0xFF) for JSON
- **Ports**: rk_collector connects to 8100 (WS+HTTP), web-backend :8000, processor :8101
- **Recording**: .ts written during session, remuxed to single .mp4 (A+V) on session close
- **Config**: All PC services read from `parrot.config.json` (project root), no env vars
- **Control**: start_capture / stop_capture / close_camera commands via WebSocket JSON
- **Preview**: MJPEG stream at GET /stream.mjpeg (multipart/x-mixed-replace)
- **Deployment**: `deploy/install-pc.sh`（含 `web/dist` 构建）+ `scripts/deploy-pc.sh`（开发机）+ `deploy/install-gpu.sh` (GPU workstation)

## Implementation Status

### Phase 1+2 (完成)
- [x] RK3568 采集端：FFmpeg h264_v4l2m2m + ALSA → MPEG-TS，close_camera 命令
- [x] PC Python 微服务：collector :8100 / processor :8101 / web-backend :8000
- [x] Web UI (React + Ant Design)：Dashboard、Sessions、Segments、Training、Config
- [x] GPU 工作站服务：training :8200 / llm :8201（192.168.1.88）
- [x] 统一配置 `parrot.config.json`（data_dir 可配置，支持 NAS）
- [x] MJPEG 预览流 /stream.mjpeg
- [x] 磁盘用量 /api/config/disk
- [x] 分析工具链：audio_analysis → segment → classify
- [x] 训练工具：CNN/TinyML + LLM 辅助标注

### Phase 3 (进行中)
- [x] Phase 3.1+3.2 后端（FFmpeg 采集、MPEG-TS 协议、统一配置）— 33 tests passing
- [x] Phase 3.3 Web 前端（采集页、媒体库、Config 更新）— Tasks 13-20 全部完成，已合并到 develop
- [ ] Task 11: RK3568 部署新版（设备上线后执行）— 见 `docs/superpowers/handoff/2026-05-02-phase3-handoff.md`
- [ ] ESP32-S3-BOX-3 firmware

## 下一步开发入口

- **交接文档**：`docs/superpowers/handoff/2026-05-02-phase3-handoff.md`
- **Phase 3.3 计划**：`docs/superpowers/plans/2026-05-02-phase3.3-web.md`（Tasks 13-20）
- **设计规格**：`docs/superpowers/specs/2026-05-02-collect-redesign.md`
