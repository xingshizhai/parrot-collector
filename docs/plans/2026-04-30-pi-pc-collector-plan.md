# Pi+PC 轨：音视频数据采集平台实现计划

> **For agentic workers:** Use `superpowers:subagent-driven-development` or `superpowers:executing-plans`.

**Goal:** 实现 Raspberry Pi 2B + C920 采集端和 Ubuntu PC 接收端，覆盖 Phase 1.1 + 1.2。

**对应设计：** `docs/superpowers/specs/2026-04-30-parrot-collector-design.md`

---

## 状态总览：全部完成 ✅

> **20 个 commits** on `develop` branch | **39 Python tests** passing

---

## 1. Pi 端（C, libwebsockets + V4L2 + ALSA）

| 文件 | 状态 | Commit |
|------|------|--------|
| `src/pi_collector/protocol.h` | ✅ | 6667d30 |
| `src/pi_collector/protocol.c` | ✅ | 6667d30 |
| `src/pi_collector/ws_queue.h` | ✅ | d812a91 |
| `src/pi_collector/ws_queue.c` | ✅ | d812a91 |
| `src/pi_collector/config.h` | ✅ | a881a33 |
| `src/pi_collector/config.c` | ✅ | a881a33 |
| `src/pi_collector/main.c` | ✅ | a881a33 / 65ec9c3 |
| `src/pi_collector/video_capture.c` | ✅ | 16d2dc6 |
| `src/pi_collector/audio_capture.c` | ✅ | ac24279 |
| `src/pi_collector/ws_client.c` | ✅ | 65ec9c3 |
| `CMakeLists.txt` | ✅ | a881a33 |
| `test/test_protocol.c` | ✅ 30 tests | 6667d30 |
| `test/test_ws_queue.c` | ✅ 9 tests | d812a91 |
| `test/Makefile.protocol` | ✅ | 6667d30 |

**Pi 端功能清单：**
- [x] PARROT v1 二进制帧封装/解封装（CRC16-CCITT，大端）
- [x] 64 项环形缓冲区（满时丢视频帧，音频帧阻塞）
- [x] CLI 参数解析（--ws-url, --video-device, --audio-device, --width, --height）
- [x] 三线程模型（video + audio + ws_send）
- [x] V4L2 H.264 采集（mmap 4 buffers, select() 轮询, VIDIOC_STREAMON/OFF）
- [x] ALSA PCM 音频采集（48kHz/16bit/stereo, underrun recovery）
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

以下任务需要 Pi 2B 硬件 + Ubuntu PC 环境：

- [ ] **Pi 端编译**：`sudo apt install libwebsockets-dev libasound2-dev cmake build-essential` → `cmake .. && make`
- [ ] **Pi 端运行**：`./pi_collector --ws-url ws://<PC_IP>:8765`
- [ ] **PC 端运行**：`python -m src.pc_collector --ws-port 8765 --http-port 8766 --output ./recordings`
- [ ] **Web 监控**：浏览器打开 `http://localhost:8766`
- [ ] **端到端验证**：Pi 推流 → PC 接收 → MP4/WAV 文件生成
- [ ] **音频测试**：C920 麦克风录音 → WAV 文件可播放
- [ ] **视频测试**：C920 H.264 流 → MP4 文件可用 ffplay 播放
- [ ] **断连重连**：拔掉 Pi 网线 → 5s 后重连 → 新 session 创建
- [ ] **心跳超时**：停止 Pi 端 → 60s 后 PC 端检测断连
- [ ] **分析工具**：对录制 WAV 运行 `tools/analyze/audio_analysis.py`
- [ ] **切割测试**：运行 `tools/analyze/segment.py` 切割静音段
- [ ] **分类测试**：运行 `tools/analyze/classify.py` 分类片段

---

## 6. 已知限制

| 项目 | 说明 |
|------|------|
| C 代码未编译验证 | 当前 Windows 环境无 gcc + V4L2/ALSA 头文件，需在 Pi 2B 上验证 |
| websockets 库版本 | websockets 16.0 有 deprecation warning（`WebSocketServerProtocol` 已废弃），可升级到新版 API 或使用 `ws_protocol` 替代 |
| 训练模型未实际运行 | TensorFlow/Keras 模型训练需要 GPU 或 Linux 环境，结构正确但未跑通完整流程 |
| LLM 分类需 API Key | CloudWhisperBackend 需要 OpenAI API key，LocalWhisperBackend 需要 HuggingFace 模型下载 |
