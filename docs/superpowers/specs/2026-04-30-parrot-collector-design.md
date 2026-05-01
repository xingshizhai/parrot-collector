# Parrot Collector — 音视频数据采集与分析平台设计

> **For agentic workers:** REQUIRED: Use `superpowers:subagent-driven-development` (if subagents available) or `superpowers:executing-plans` to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**目标：** 使用 RK3568 + USB 摄像头采集鹦鹉音视频（MPP 硬件 H.264 编码，低 CPU 占用），通过网络实时推流到 Ubuntu PC，PC 端接收存储后通过信号处理和 LLM 做离线分析，最终形成鹦鹉音频数据库、训练 TinyML 模型部署到 ESP32 设备、并探索鹦鹉语言理解。

**核心原则：** RK3568 端极简（V4L2 采集 + MPP 编码 + 发送），PC 端承担复杂逻辑（接收、存储、分析、训练、Web 监控）。

---

## 1. 分阶段实现路线

| 阶段 | 目标 | 交付物 |
|------|------|--------|
| **Phase 1.1** | 采集 + 存储 + 传统信号分析 | Pi 采集端、PC 接收服务、音频特征提取、自动标注 |
| **Phase 1.2** | LLM 辅助识别 + 模型训练 | 本地/云端 LLM 集成、TinyML 模型训练与导出 |
| **Phase 2** | 语言理解 + AI 对讲 | 多模态分析、含义推断、对讲原型 |

本设计文档覆盖 **Phase 1.1 + Phase 1.2** 的完整架构。Phase 2 在 Phase 1 完成后另行设计。

---

## 2. 系统架构

```
┌─────────────────┐     WebSocket (PARROT v1)      ┌────────────────────────────────────┐
│  RK3568         │ ───────────────────────────────▶│  Ubuntu PC                          │
│  USB Camera     │    H264 视频帧 (type=0x01)       │                                     │
│  + MPP Encoder  │    PCM 音频帧 (type=0x02)        │  ┌──────────────┐  ┌─────────────┐  │
│  + ALSA         │    控制帧 (type=0xFF)            │  │ pc_collector │  │ Web Monitor │  │
│  + libwebsockets│                                 │  │ :8765        │  │ :8766       │  │
└─────────────────┘                                 │  └──────┬───────┘  └──────┬──────┘  │
                                                     │         │               │         │
                                                     │         ▼               │         │
                                                     │  ┌──────────────┐      │         │
                                                     │  │ FFmpeg + WAV │      │         │
                                                     │  │ MP4 存储     │◀─────┘         │
                                                     │  └──────┬───────┘               │
                                                     │         │                       │
                                                     │         ▼                       │
                                                     │  ┌──────────────┐               │
                                                     │  │ tools/       │               │
                                                     │  │  analyze/    │               │
                                                     │  │  train/      │               │
                                                     │  └──────────────┘               │
                                                     └─────────────────────────────────┘
```

---

## 3. 项目结构

```
parrot-collector/
├── src/
│   ├── rk_collector/              # RK3568 采集端 (C)
│   │   ├── main.c                 # 入口：初始化 V4L2 + ALSA + MPP + WebSocket
│   │   ├── video_capture.c        # V4L2 读取 + MPP H.264 硬件编码
│   │   ├── audio_capture.c        # ALSA 读取 PCM 音频
│   │   ├── mpp_encoder.c          # Rockchip MPP 编码器封装
│   │   ├── ws_client.c            # WebSocket 客户端（连接 PC）
│   │   ├── protocol.c             # PARROT 二进制帧封装/解封装
│   │   └── config.h               # 编译时可配置参数
│   │
│   └── pc_collector/              # PC 接收端 + Web 监控 (Python)
│       ├── __main__.py            # 入口
│       ├── ws_server.py           # WebSocket 服务端 (:8765)
│       ├── http_server.py         # Web 监控服务 (:8766)
│       ├── recorder.py            # MP4/WAV 录制器（FFmpeg 子进程）
│       ├── protocol.py            # PARROT 协议解析（与 rk_collector 对应）
│       ├── web_ui/                # Web 前端资源
│       │   ├── index.html         # 仪表盘页面
│       │   ├── app.js             # 前端逻辑 + Canvas 波形绘制
│       │   └── style.css          # 样式
│       └── config.py              # 可配置参数
│
├── tools/
│   ├── analyze/                   # 数据分析工具
│   │   ├── audio_analysis.py      # 音频特征提取（RMS, MFCC, 频谱）
│   │   ├── video_analysis.py      # 视频帧分析（运动检测, 帧间差分）
│   │   ├── sync_timeline.py       # 音视频时间轴对齐工具
│   │   ├── segment.py             # 按静音段自动切割音频片段
│   │   └── classify.py            # 规则引擎 + 轻量分类器（Phase 1.1）
│   ├── train/                     # 模型训练
│   │   ├── prepare_dataset.py     # 数据集准备（标注、分割）
│   │   ├── train_model.py         # TinyML 模型训练
│   │   └── llm_classify.py        # LLM 辅助标注（Phase 1.2）
│   └── common/                    # 共享工具
│       └── db.py                  # SQLite 数据库操作
│
├── CMakeLists.txt                 # RK3568 端 CMake 构建
├── requirements.txt               # PC 端 Python 依赖
├── README.md
└── docs/
    ├── protocol.md                # PARROT 二进制协议规范
    └── superpowers/
        └── specs/                 # 设计文档
```

**为什么这样拆分**：
- `src/rk_collector/` 是纯 C 代码，针对 Linux V4L2/ALSA/MPP，极简实现
- `src/pc_collector/` 是纯 Python 代码，包含接收服务和 Web 监控，同一进程双端口
- `tools/` 是纯 Python 数据分析和训练代码，离线运行，不依赖嵌入式环境
- 四者职责清晰，互相独立

---

## 4. RK3568 采集端

### 4.1 技术栈

C + V4L2 + ALSA (libasound) + MPP (硬件视频编码器) + libwebsockets + pthreads + CMake

### 4.2 视频采集

- 打开 `/dev/video0`，设置 V4L2 格式为 NV12（`V4L2_PIX_FMT_NV12`）或 YUYV（`V4L2_PIX_FMT_YUYV`）
- 分辨率：1280x720 或 1920x1080（默认 1080p@30fps）
- mmap 方式建立帧缓冲队列（4 个 buffer）
- 从 V4L2 输出队列读取原始 YUV 帧
- 通过 MPP 硬件编码器编码为 H.264 NALU，按 PARROT 协议封装后写入 `ws_queue`

**MPP 编码器配置**：
- 编码格式：H.264 High Profile 或 H.265（CLI 可选 `--codec`）
- 码率控制：CBR，默认 2Mbps（CLI 可选 `--bitrate`）
- GOP 大小：fps × 2（默认 60）
- NALU 分片：MTU 大小（1500 字节），便于网络传输

### 4.3 音频采集

- 打开 ALSA 设备（USB 麦克风如 C920，或 I2S 麦克风阵列）
- 配置：32kHz / 16-bit / stereo
- 每次读取 1024 帧（~34ms @ 32kHz）
- 按 PARROT 协议封装后写入 `ws_queue`

### 4.4 WebSocket 推流

**线程模型：**
```
main thread ──┬── video_capture_thread ──▶ write to ws_queue
              ├── audio_capture_thread ──▶ write to ws_queue
              └── ws_send_thread ◀─────── read from ws_queue
                                           │
                                           ▼
                                      WebSocket send (binary)
```

- 视频和音频采集各自独立线程，将帧数据写入无锁环形队列
- `ws_send_thread` 从队列读取并发送，保证单线程写 WebSocket
- 队列满时丢弃最旧的视频帧（保证实时性），音频帧不丢弃

**重连机制：**
- 连接断开后每 5s 尝试重连
- 重连成功后发送 `{"cmd":"start_session"}` 控制帧，告知 PC 端重新开始录制会话
- 心跳：每 30s 发送 `{"cmd":"heartbeat","uptime_ms":N}`

---

## 5. WebSocket 二进制协议（PARROT v1）

### 5.1 帧格式

```
Byte offset:  0        4         5         6          8           12        16       18
            ┌────────┬─────────┬─────────┬──────────┬───────────┬─────────┬───────┬───────┐
            │ MAGIC "PARR"     │ TYPE    │ VERSION │ SEQ_NUM   │ TIMESTAMP │ LENGTH │ CRC16 │ PAYLOAD │
            │ (0x50415252)     │ (1B)    │ (1B)    │ (2B, BE)  │ (4B, BE)  │ (4B, BE)│ (2B)  │ var len │
            └────────┴─────────┴─────────┴──────────┴───────────┴─────────┴───────┴───────┘
```

| 字段 | 字节偏移 | 长度 | 说明 |
|------|---------|------|------|
| MAGIC | 0 | 4 | 固定 0x50415252 ("PARR")，大端 |
| TYPE | 4 | 1 | 0x01=H264 视频帧, 0x02=PCM 音频帧, 0xFF=控制帧 |
| VERSION | 5 | 1 | 协议版本，当前 0x01 |
| SEQ_NUM | 6 | 2 | 帧序列号（每类帧独立计数，uint16 大端） |
| TIMESTAMP | 8 | 4 | Unix 毫秒时间戳（uint32 大端） |
| LENGTH | 12 | 4 | payload 长度（字节，uint32 大端） |
| CRC16 | 16 | 2 | CRC16-CCITT 校验（覆盖 header[0..15] + payload） |
| PAYLOAD | 18 | 变长 | H.264 NALU / PCM 数据 / JSON 控制消息 |

### 5.2 控制帧（FRAME_TYPE=0xFF）

| 命令 | Payload | 方向 | 说明 |
|------|---------|------|------|
| `start_session` | `{"cmd":"start_session","config":{"resolution":"1080p","audio_rate":48000}}` | Pi→PC | Pi 开始新录制会话，告知采集参数 |
| `stop_session` | `{"cmd":"stop_session"}` | Pi→PC | Pi 正常关闭前发送（可选） |
| `heartbeat` | `{"cmd":"heartbeat","uptime_ms":123456}` | Pi→PC | 心跳保活，每 30s |

### 5.3 超时与丢帧检测

- PC 端超 60s 未收到任何帧（视频、音频、控制帧均计入）视为 Pi 端断连
- SEQ_NUM 不连续表示丢帧，PC 端记录丢帧统计到元数据 JSON
- 视频帧丢弃不影响音频帧连续性，反之亦然

详细协议文档见 `docs/protocol.md`。

---

## 6. PC 接收端

### 6.1 技术栈

Python 3.12 + asyncio + websockets + aiohttp + FFmpeg (subprocess)

### 6.2 WebSocket 服务（端口 8765）

```
ws_server.py:
  ├── 启动 WebSocket 服务器 (:8765)
  ├── 等待 Pi 端连接
  │
  ├── on_connect:
  │   └── 收到 start_session 帧后:
  │       ├── 创建新录制文件: parrot_YYYYMMDD_HHMMSS.{mp4,wav,json}
  │       ├── 启动 FFmpeg 子进程:
  │       │   └── ffmpeg -y -f h264 -i pipe:0 -c:v copy output.mp4
  │       └── 打开 WAV 文件 (wave module, 48kHz/16bit/stereo)
  │
  ├── on_frame(type=0x01):
  │   └── 写入 FFmpeg stdin pipe (H264 NALU)
  │
  ├── on_frame(type=0x02):
  │   └── 写入 WAV 文件 (PCM data)
  │
  ├── on_frame(type=0xFF):
  │   ├── heartbeat: 更新心跳时间
  │   ├── start_session: 开始新录制
  │   └── stop_session: 关闭文件, 终止 FFmpeg
  │
  └── on_disconnect:
      └── 优雅关闭所有文件，写入最终元数据 JSON
```

### 6.3 文件命名与存储

- 视频：`recordings/YYYY/MM/DD/parrot_YYYYMMDD_HHMMSS.mp4`
- 音频：`recordings/YYYY/MM/DD/parrot_YYYYMMDD_HHMMSS.wav`
- 元数据：`recordings/YYYY/MM/DD/parrot_YYYYMMDD_HHMMSS.json`

元数据 JSON 示例：
```json
{
  "session_id": "20260430_142103",
  "start_time": "2026-04-30T14:21:03+08:00",
  "end_time": "2026-04-30T14:25:17+08:00",
  "duration_ms": 254000,
  "video_frames": 7620,
  "audio_frames": 12187,
  "video_dropped_frames": 15,
  "audio_dropped_frames": 0,
  "resolution": "1920x1080",
  "audio_format": "48kHz/16bit/stereo"
}
```

### 6.4 Web 监控服务（端口 8766）

**技术选型：** Python `aiohttp` 嵌入式 HTTP 服务，和 WebSocket 服务同一进程。

**界面布局（侧栏 + 双面板）：**

| 区域 | 内容 | 更新方式 |
|------|------|----------|
| 左侧栏 | 连接状态、Start/Stop 控制、配置入口 | SSE 实时推送 |
| 右上 — 音频 | 实时音频电平波形图（30s 滚动窗口） | Canvas 绘制，500ms 刷新 |
| 右下 — 视频 | 视频预览缩略图（每 2s 从 I-frame 转 JPEG） | 2s 刷新 |
| 底部 | 最近录制文件列表 | 录制结束时更新 |

**关键实现：**

- **实时推送**：Server-Sent Events (SSE)，PC 端推送音频电平和连接状态到浏览器。
- **视频预览**：PC 端定期从 H264 流中抽取 I-frame，通过 FFmpeg subprocess 转为 JPEG（`-vframes 1 -f image2`），不增加 Pi 端负担。
- **前端**：纯 HTML + JS + Canvas，无框架依赖。
- **配置**：弹窗形式，可配置端口、输出路径、分辨率、音频采样率。

---

## 7. 数据分析服务（Phase 1.1 + 1.2）

### 7.1 Phase 1.1：传统信号处理

#### 音频特征提取 (`tools/analyze/audio_analysis.py`)

从 WAV 文件提取特征，输出 JSON 时间序列：

- RMS 能量（每 100ms 窗口）
- MFCC（13 维，每 100ms）
- 频谱质心（每 100ms）
- 过零率（每 100ms）
- 频谱带宽（每 100ms）

依赖：`librosa`, `numpy`, `scipy`

#### 鹦鹉叫声分类 (`tools/analyze/classify.py`)

两步流程：

1. **规则过滤**：频率范围 1-8kHz（鹦鹉叫声音频特征），RMS > 阈值，持续时长 > 50ms
2. **轻量分类器**：scikit-learn 随机森林或 SVM，输入为 MFCC 特征向量，输出分类：
   - `parrot_call` — 鹦鹉叫声
   - `human_voice` — 人声
   - `ambient_noise` — 环境噪音

输出带标注的音频片段数据库（SQLite）。

#### 音频片段切割 (`tools/analyze/segment.py`)

**录制策略：连续录制，后期智能切割。**

PC 端对每个录制会话保存完整的 MP4/WAV 文件（不做实时过滤），分析工具按活跃时段切割成有意义的短片段。

- 按静音段自动切分 WAV 文件
- 静音阈值：RMS < -50dBFS，持续 > 2s
- 每段输出为独立 WAV 文件（1-30s），命名：`segment_YYYYMMDD_HHMMSS.wav`
- 附带标注 JSON sidecar
- 每个切割片段包含：叫声段 + 前后 30s 上下文（鹦鹉叫之前的行为是重要特征）
- 原始完整文件保留策略：保留 7 天，过期自动清理；切割后的片段永久保存

#### 视频分析 (`tools/analyze/video_analysis.py`)

从 MP4 文件提取帧：

- 运动检测：固定区域帧间差分（因摄像头固定视角）
- 输出 JSON 时间序列，标注运动活跃时段
- 依赖：`opencv-python`, `numpy`

#### 时间轴对齐 (`tools/analyze/sync_timeline.py`)

- 读取音频和视频的 JSON 时间序列
- 按时间戳对齐，生成联合标注文件
- 输出格式：`{"timestamp_ms": N, "audio_features": {...}, "video_features": {...}}`

#### 数据库（SQLite）

轻量 SQLite 存储：

| 表 | 内容 |
|----|------|
| `segments` | 音频片段元数据（文件路径、时长、时间戳） |
| `labels` | 标注结果（片段 ID、分类、置信度、来源） |
| `sessions` | 录制会话元数据 |
| `models` | 训练模型记录（路径、精度、训练日期） |

### 7.2 Phase 1.2：LLM 辅助识别

#### 本地 LLM 方案（推荐中长期方向）

- **模型选择**：Whisper-large-v3（语音识别排除人声）、PANNs（通用声音分类）、Qwen-Audio（多模态理解）
- **运行环境**：Ubuntu PC，需要 GPU 或足够 CPU 算力
- **优势**：全量处理音频片段，零 API 成本，数据不出本地

#### 云端 API 方案（短期验证）

- 使用 OpenAI Whisper API 或其他云端音频模型做少量验证
- 仅用于对比 Phase 1.1 规则引擎的标注质量

#### 统一 ModelBackend 接口

```python
class ModelBackend(ABC):
    @abstractmethod
    def classify_audio(self, wav_path: str) -> AudioClassification:
        """返回分类结果和置信度"""
    
    @abstractmethod
    def transcribe(self, wav_path: str) -> str:
        """语音识别，用于排除人声"""
```

支持两种实现：`LocalWhisperBackend`（HuggingFace Transformers）和 `CloudWhisperBackend`（OpenAI API）。

#### 结果融合

- Phase 1.1 规则结果 + LLM 结果对比
- 不一致的片段标记为需人工复核
- 高质量标注集用于模型训练

---

## 8. 模型训练（Phase 1.2）

训练流程生成**两套模型**，分别面向 ESP32 端实时检测和 PC 端高精度分析。

### 8.1 数据集准备 (`tools/train/prepare_dataset.py`)

- 从 SQLite 读取带标注片段
- 按 80/10/10 分割 train/val/test
- 提取 Log-Mel 频谱图（128 bins, 25ms window, 10ms hop）
- 生成训练 manifest

### 8.2 小模型：ESP32-S3 端检测

用于 ESP32 设备实时检测鹦鹉叫声，触发特定功能。

| 属性 | 值 |
|------|------|
| 架构 | 轻量 CNN / DS-CNN |
| 输入 | Log-Mel 频谱图（128x~100） |
| 输出 | 二分类（parrot_call / other） |
| 参数量 | 50K-100K |
| 量化 | INT8 |
| 模型大小 | < 200KB |
| 推理延迟 | < 100ms |
| 评估指标 | 召回率 > 90%，精确率 > 80% |
| 导出格式 | TensorFlow Lite (`.tflite`) |
| 部署方式 | ESP-DSP / TFLite Micro 加载到 ESP32-S3 |

- 支持增量训练（旧模型 + 新数据重训）

### 8.3 大模型：PC 端高精度分析

用于 PC 端离线处理、高精度分类、叫声类型识别、多模态语言分析。

| 属性 | 值 |
|------|------|
| 架构 | ResNet / EfficientNet 变体（音频）+ 多模态融合（音视频） |
| 输入 | Log-Mel 频谱图 + 视频特征（Phase 2 加入） |
| 输出 | 多分类（parrot_call / human_voice / ambient_noise + 叫声类型子分类） |
| 参数量 | 百万级 |
| 精度 | FP16 / FP32 |
| 推理环境 | Ubuntu PC（推荐 GPU，CPU 亦可） |
| 导出格式 | ONNX / PyTorch / HuggingFace |
| 用途 | 高精度分类、叫声类型识别、语言理解分析（Phase 2 AI 对讲基础） |

- 两套模型共用同一套数据集，但特征提取和模型架构不同
- 训练脚本通过 `--model-size small|large` 参数切换

### 8.4 评估指标

**小模型（ESP32）：**
- **召回率优先**：不漏掉鹦鹉叫声（召回率 > 精确率）
- 目标：召回率 > 90%，精确率 > 80%
- 误判不影响数据收集（多录比漏录好）

**大模型（PC）：**
- 目标：召回率 > 95%，精确率 > 90%
- 支持多分类 + 子类型标注
- 用于提升标注数据集质量，反哺小模型训练

---

## 9. 构建与部署

### 9.1 RK3568 端构建

```bash
# 在 RK3568 上（Debian/Ubuntu 环境）
sudo apt install libwebsockets-dev libasound2-dev librockchip-mpp-dev cmake build-essential
mkdir build && cd build
cmake ..
make -j4
```

### 9.2 PC 端安装

```bash
cd parrot-collector
pip install -r requirements.txt

# 启动接收服务 + Web 监控
python -m src.pc_collector --ws-port 8765 --http-port 8766 --output ./recordings
```

### 9.3 使用流程

1. 启动 PC 端接收服务 + Web 监控（浏览器打开 `http://localhost:8766`）
2. 启动 RK3568 端采集程序（`./rk_collector --ws-host 192.168.1.101 --ws-port 8765`）
3. 数据自动保存到 PC 的 `recordings/` 目录
4. 用 `tools/analyze/` 离线分析数据
5. 用 `tools/train/` 训练模型并导出到 ESP32

### 9.4 requirements.txt

```
websockets>=12.0
aiohttp>=3.9
librosa>=0.10
numpy>=1.24
scipy>=1.11
opencv-python>=4.8
scikit-learn>=1.3
soundfile>=0.12
tensorflow>=2.15        # 训练用，可选
pydub>=0.25             # 音频切割
```

---

## 10. 验证方案

### 10.1 单元测试

| 模块 | 测试内容 |
|------|----------|
| `protocol.c` | 帧封装/解析正确性、CRC16 校验、大小端 |
| `protocol.py` | 帧解析、序列号检测、控制帧解析 |
| `recorder.py` | WAV/MP4 文件格式正确性 |
| `audio_analysis.py` | 特征提取值范围、MFCC 维度 |
| `classify.py` | 分类器准确率、规则引擎边界 |

### 10.2 集成测试

- RK3568 推流 → PC 接收 → 文件保存 → 用 ffplay/vlc 播放验证
- 断连重连：人为断开网络，验证 5s 重连 + 新会话创建
- 心跳超时：停止采集端，验证 PC 端 60s 后检测断连

### 10.3 性能测试

- RK3568 CPU 占用 < 20%，无丢帧（连续录制 1 小时，MPP 硬件编码 ~5% CPU）
- PC 端 FFmpeg CPU 占用 < 5%（`-c:v copy` 模式）
- Web 监控内存占用 < 200MB（连续运行 24 小时）

### 10.4 端到端

- 录制 5 分钟鹦鹉活动视频，PC 端成功回放
- 分析工具提取音频特征，自动标注鹦鹉叫声
- 切割出的片段可用 VLC 播放验证

---

## 11. 风险与缓解

| 风险 | 影响 | 缓解 |
|------|------|------|
| MPP SDK 版本差异 | 不同 BSP 版本 API 不兼容 | 使用 Rockchip 官方 BSP 中的 MPP 版本 |
| USB 摄像头格式兼容性 | 部分摄像头不支持 NV12 | 支持 YUYV 备选格式（--fmt yuyv） |
| 网络不稳定 | 数据丢失 | WebSocket 重连 + 队列缓冲 + 丢帧统计 |
| LLM 标注成本高 | Phase 1.2 推进慢 | 优先本地模型，云端 API 仅做验证 |
| ESP32 模型部署内存不足 | 模型无法运行 | INT8 量化 + 参数量控制在 100K 以内 |

---

**下一步**：使用 `superpowers:writing-plans` 技能创建 Phase 1.1 的详细实现计划。
