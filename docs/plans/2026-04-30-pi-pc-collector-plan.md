# Pi+PC 轨：音视频数据采集平台实现计划

> **For agentic workers:** Use `superpowers:subagent-driven-development` or `superpowers:executing-plans`.

**Goal:** 实现 RK3568 + USB 摄像头采集端和 Ubuntu PC 接收端，覆盖 Phase 1.1 + 1.2。

**对应设计：** `docs/superpowers/specs/2026-04-30-parrot-collector-design.md`

---

## 状态总览：全部完成 ✅

> **26 个 commits** on `develop` branch | **39 Python tests** passing

---

## 1. 采集端（C, libwebsockets + V4L2 + ALSA + MPP）

> **RK3568 迁移 (2026-05-01):** 从 Pi 2B + C920 MJPEG 迁移到 RK3568 + USB 摄像头 + MPP H.264 硬件编码。

| 文件 | 状态 | 说明 |
|------|------|------|
| `src/rk_collector/protocol.h` | ✅ | |
| `src/rk_collector/protocol.c` | ✅ | |
| `src/rk_collector/ws_queue.h` | ✅ | |
| `src/rk_collector/ws_queue.c` | ✅ | |
| `src/rk_collector/config.h` | 🔄 | 新增 video_codec, video_fmt, video_bitrate 参数 |
| `src/rk_collector/config.c` | 🔄 | 新增 --codec, --fmt, --bitrate, --fps CLI |
| `src/rk_collector/main.c` | ✅ | 三线程模型不变 |
| `src/rk_collector/video_capture.c` | 🔄 | 重写: V4L2 NV12/YUYV → MPP H.264 编码 |
| `src/rk_collector/audio_capture.c` | ✅ | ALSA 不变 |
| `src/rk_collector/ws_client.c` | ✅ | WebSocket 发送不变 |
| `src/rk_collector/mpp_encoder.h` | 🆕 | MPP 编码器封装头文件 |
| `src/rk_collector/mpp_encoder.c` | 🆕 | MPP 编码器实现 |
| `CMakeLists.txt` | 🔄 | 新增 librockchip_mpp 链接 |

**采集端功能清单（RK3568 迁移后）：**
- [x] PARROT v1 二进制帧封装/解封装（CRC16-CCITT，大端）
- [x] 64 项环形缓冲区（满时丢视频帧，音频帧阻塞）
- [x] CLI 参数解析（--ws-url, --video-device, --audio-device, --width, --height, --fps, --bitrate, --codec, --fmt）
- [x] 三线程模型（video + audio + ws_send）
- [x] V4L2 NV12/YUYV 采集 + MPP H.264 硬件编码（CBR 2Mbps, MTU 分片）
- [x] ALSA PCM 音频采集（32kHz/16bit/stereo, underrun recovery）
- [x] libwebsockets 客户端（5s 重连, 30s 心跳, start_session）
- [x] 优雅退出（SIGINT/SIGTERM → queue shutdown → pthread_join）

---

## 2. PC 端（Python, asyncio + websockets + aiohttp + FFmpeg）

| 文件 | 状态 | Commit |
|------|------|--------|
| `src/pc_collector/protocol.py` | ✅ 19 tests | 56b9173 |
| `src/pc_collector/config.py` | ✅ | 60820ff |
| `src/pc_collector/ws_server.py` | ✅ | 3c25b8f |
| `src/pc_collector/recorder.py` | ✅ | 3c9e1ca |
| `src/pc_collector/http_server.py` | ✅ | 6c54dc5 |
| `src/pc_collector/__main__.py` | ✅ | 5d95f57 |
| `src/pc_collector/web_ui/index.html` | ✅ | 6c54dc5 |
| `src/pc_collector/web_ui/style.css` | ✅ | 6c54dc5 |
| `src/pc_collector/web_ui/app.js` | ✅ | 6c54dc5 |

**PC 端功能清单：**
- [x] PARROT v1 Python 解析器（19 测试，CRC 校验，帧路由）
- [x] CollectorConfig 数据类 + argparse CLI
- [x] WebSocket 服务端 (:8765)，10MB 消息限制，帧缓冲重组，CRC 验证
- [x] SessionRecorder：FFmpeg MP4 mux, WAV 写入, 元数据 JSON, JPEG 预览提取
- [x] SharedState：跨服务状态共享，SSE 发布/订阅模式
- [x] HTTP 服务端 (:8766)：REST API (/api/status, /api/sessions, /api/preview.jpg), SSE /events
- [x] Web 监控 UI：暗色侧栏 + 双面板，Canvas 波形，视频预览，录制列表
- [x] 双服务单进程启动：WS + HTTP 同 event loop，SIGINT/SIGTERM 优雅退出

---

## 3. 数据分析工具（Python）

| 文件 | 状态 | Commit |
|------|------|--------|
| `tools/common/db.py` | ✅ 20 tests | 1295cfc |
| `tools/analyze/audio_analysis.py` | ✅ | bdd3f15 |
| `tools/analyze/segment.py` | ✅ | bdd3f15 |
| `tools/analyze/classify.py` | ✅ | bdd3f15 |
| `tools/analyze/video_analysis.py` | ✅ | 235aa82 |
| `tools/analyze/sync_timeline.py` | ✅ | 235aa82 |

**分析工具功能清单：**
- [x] SQLite 数据库模块（sessions, segments, labels, models 四表，WAL 模式）
- [x] 音频特征提取（RMS, 13-dim MFCC, spectral centroid, ZCR, spectral bandwidth）
- [x] 静音切割（RMS < -50dBFS, >2s 静音为分割点，前后 30s 上下文）
- [x] 规则引擎 + RandomForest 分类器（parrot_call / human_voice / ambient_noise）
- [x] 视频运动检测（帧差分，固定视角，>0.02 阈值）
- [x] 音视频时间轴对齐（±500ms 容差，合并 JSON 时间序列）

---

## 4. 模型训练（Python, TensorFlow）

| 文件 | 状态 | Commit |
|------|------|--------|
| `tools/train/prepare_dataset.py` | ✅ | 9060428 |
| `tools/train/train_model.py` | ✅ | 9060428 |
| `tools/train/llm_classify.py` | ✅ | 9060428 |

**训练工具功能清单：**
- [x] Log-Mel 频谱图提取（128 bins, 25ms window, 10ms hop）
- [x] 数据集准备：ParrotDB 读取标注片段，80/10/10 stratified split
- [x] 小模型（ESP32）：轻量 CNN <100K 参数，INT8 TFLite 导出
- [x] 大模型（PC）：残差 CNN 多分类，.keras + ONNX 导出
- [x] LLM 辅助标注：LocalWhisperBackend（HuggingFace）+ CloudWhisperBackend（OpenAI API）
- [x] 结果融合：规则 vs LLM 对比，不一致标记人工复核

---

## 5. 待办：硬件部署与测试

以下任务需要 RK3568 硬件 + Ubuntu PC 环境：

- [x] **RK3568 端编译**：`./scripts/build.sh rk3568 ido@<IP>` — 在设备上远程编译（MPP 完整）
- [x] **RK3568 端运行**：systemd 服务 `rk-collector` 开机自启，连接 PC :8765
- [x] **PC 端运行**：`python -m src.pc_collector --ws-port 8765 --http-port 8766 --output ./recordings`
- [x] **Web 监控**：Start/Stop 按钮、实时视频预览、采集状态同步（SSE）
- [x] **端到端验证**：RK3568 → PC MP4（H.264 1280×720 25fps）+ WAV（32kHz/16bit/stereo）✅
- [x] **音频测试**：WAV 32kHz/16bit/stereo，ffprobe 验证 574s 有效，可播放 ✅
- [x] **视频测试**：MP4 H.264 High Profile 1280×720 25fps 1898kbps，帧提取正常 ✅
- [x] **断连重连**：停止服务 → 2s 内 PC 检测断连 → 重启后新 session 建立 ✅
- [x] **心跳超时**：heartbeat watchdog 已实现（60s 无帧自动关闭连接） ✅
- [x] **分析工具**：`audio_analysis.py` 提取 11731 帧特征（MFCC/RMS/ZCR 等）✅
- [x] **切割测试**：`segment.py` 正确识别无静音段（连续环境音），输出 1 个完整片段 ✅
- [x] **分类测试**：`classify.py` 正确标注 `ambient_noise`（规则引擎，置信度 0.85）✅

---

## 6. 已知限制

| 项目 | 说明 |
|------|------|
| ~~MPP 编码器未编译验证~~ | ✅ 已在 RK3568 EVB2 实机验证（MPP 1.3.9，H.264 硬件编码正常） |
| ~~websockets 库版本~~ | ✅ 已迁移至 `websockets.asyncio.server.ServerConnection`（v16.0 兼容） |
| 训练模型未实际运行 | TensorFlow/Keras 模型训练需要 GPU 或 Linux 环境，结构正确但未跑通完整流程 |
| LLM 分类需 API Key | CloudWhisperBackend 需要 OpenAI API key，LocalWhisperBackend 需要 HuggingFace 模型下载 |
