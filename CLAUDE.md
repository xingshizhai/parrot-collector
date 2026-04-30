# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**Parrot Collector** is an audio/video data collection and analysis platform for parrot sound recognition. Two parallel tracks:

1. **ESP32-S3-BOX-3 firmware** — parrot sound recording with real-time WiFi streaming (extends parrot-buddy project)
2. **Raspberry Pi 2B + C920 camera** — AV data collection station with H.264 video + PCM audio streaming to PC

License: GPL-3.0

## Current State

The repository is in the **documentation/planning phase** on the `develop` branch. No source code has been committed yet. All implementation details are in `docs/`:

| File | Purpose |
|------|---------|
| `docs/design/2026-04-30-parrot-collector-design.md` | Full platform design (Pi 2B + PC receiver) |
| `docs/specs/parrot-recording.md` | ESP32-S3-BOX-3 recording spec |
| `docs/plans/2026-04-23-parrot-recording-phase1.md` | Phase 1 implementation plan (detailed checklist) |
| `docs/reviews/2026-04-23-parrot-recording-phase1-chunk1-review.md` | Code review findings for Phase 1 Chunk 1 |

## Planned Architecture

### ESP32-S3-BOX-3 Track

```
components/
  agent_core/        — Event-driven core (single FreeRTOS queue)
  audio_manager/     — Audio pipeline + continuous recording
  parrot_core/       — Relaxed parrot sound detection (RMS + FFT)
  transport/         — WebSocket transport layer
  protocol/          — Binary frame protocol (PARR magic, CRC16)
  ui/                — LVGL 4-screen navigation
tools/parrot-receiver/ — Python PC receiver app
```

### Pi 2B + PC Track

```
src/
  pi_collector/      — C: V4L2 video + ALSA audio + libwebsockets
  pc_collector/      — Python: WebSocket server + FFmpeg MP4/WAV recording
tools/
  analyze/           — Audio/video feature extraction + timeline sync
  train/             — Dataset preparation + TinyML model training
```

## Build Commands (when source code exists)

### ESP32 Firmware
```bash
idf.py build              # Build firmware
idf.py -p PORT flash      # Flash to device
idf.py -p PORT monitor    # Serial monitor
idf.py menuconfig         # Configure Kconfig options
```

### Pi 2B Collector
```bash
sudo apt install libwebsockets-dev libasound2-dev cmake build-essential
mkdir build && cd build
cmake ..
make -j4
```

### PC Receiver (Python)
```bash
pip install -r requirements.txt
python -m src.pc_collector --port 8765 --output ./recordings
```

## Key Technical Decisions

- **Event system**: Single FreeRTOS queue for all inputs (ported from smart-buddy)
- **Audio protocol**: Custom binary frames — `[PARR magic 4B][type 1B][version 1B][seq 2B][timestamp 4B][length 4B][CRC16 2B][payload]`
- **Video**: C920 H.264 hardware encoder, zero CPU overhead, direct stream copy via FFmpeg
- **PC ports**: parrot-receiver uses 8000 (ESP32 audio), pc_collector uses 8765 (Pi AV)
- **Detection**: RMS + FFT frequency analysis, parrot vocal range 1-8kHz, threshold -40dBFS
- **Phase 1 FFT**: Simple O(N²) DFT — known performance limitation, replace with ESP-DSP in production

## Implementation Workflow

- Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` skill for implementation
- Phase 1 plan (`docs/plans/`) uses checkbox (`- [ ]`) syntax — mark steps as done (`- [x]`) when complete
- Each task ends with a `git commit` — follow the commit messages specified in the plan
- Review findings in `docs/reviews/` should be addressed before re-implementing affected chunks
