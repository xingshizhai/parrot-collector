# Parrot Collector — 音视频数据采集与分析平台设计

## Context

parrot-buddy 项目需要采集鹦鹉的音视频数据进行叫声分析和模型训练。当前 parrot-buddy 只有 ESP32-S3-BOX-3 的音频采集能力，缺少视频数据。本项目使用 RK3568 SoC + USB 摄像头（C920 或同类）作为固定笼边监测站，通过 MPP 硬件 H.264 编码器实现低 CPU 占用的音视频采集，持续录制并通过 WebSocket 实时推流到 PC，PC 端接收、保存、分析和训练。

本项目独立于 parrot-buddy，通过 WebSocket 协议协同。训练好的模型可部署回 parrot-buddy 的 ESP32-S3-BOX-3 设备。

---

## 1. 项目结构

```
parrot-collector/
├── src/
│   ├── rk_collector/          # RK3568 采集端 (C)
│   │   ├── main.c             # 入口：初始化 V4L2 + ALSA + MPP + WebSocket
│   │   ├── video_capture.c    # V4L2 读取 + MPP H.264 硬件编码
│   │   ├── audio_capture.c    # ALSA 读取 PCM 音频
│   │   ├── mpp_encoder.c      # Rockchip MPP 编码器封装
│   │   ├── ws_client.c        # WebSocket 客户端（连接 PC）
│   │   ├── protocol.c         # 二进制帧封装/解封装
│   │   └── config.h           # 编译时可配置参数
│   │
│   └── pc_collector/          # PC 接收端 (Python)
│       ├── __main__.py        # 入口
│       ├── ws_server.py       # WebSocket 服务端
│       ├── recorder.py        # MP4/WAV 录制器
│       ├── protocol.py        # 二进制帧解析（与 rk_collector 协议对应）
│       └── config.py          # 可配置参数
│
├── tools/
│   ├── analyze/               # 数据分析工具
│   │   ├── audio_analysis.py  # 音频特征提取（RMS, MFCC, 频谱）
│   │   ├── video_analysis.py  # 视频帧分析（运动检测, 姿态）
│   │   └── sync_timeline.py   # 音视频时间轴对齐工具
│   └── train/                 # 模型训练
│       ├── prepare_dataset.py # 数据集准备（标注、分割）
│       └── train_model.py     # TinyML 模型训练
│
├── CMakeLists.txt             # Pi 2B 端 CMake 构建
├── requirements.txt           # PC 端 Python 依赖
├── README.md
└── docs/
    └── protocol.md            # WebSocket 二进制协议规范
```

**为什么这样拆分**：
- `src/rk_collector/` 是纯 C 代码，针对 Linux V4L2/ALSA/MPP
- `src/pc_collector/` 是纯 Python 代码，针对 PC 端接收和存储
- `tools/` 是纯 Python 数据分析和训练代码，不依赖嵌入式环境
- 三者职责清晰，互相独立

---

## 2. RK3568 采集端 — 视频采集

**技术栈**：C + V4L2 + MPP (Rockchip 硬件编码器) + libwebsockets

**关键流程**：
1. 打开 `/dev/video0`，设置 V4L2 格式为 NV12（`V4L2_PIX_FMT_NV12`，MPP 编码器推荐输入格式）
2. 分辨率可配置：1280x720 或 1920x1080（默认 1080p@30fps）
3. mmap 方式建立帧缓冲队列（4 个 buffer）
4. 从 V4L2 输出队列读取原始 YUV 帧
5. 通过 MPP 硬件编码器编码为 H.264/H.265 NALU
6. 按 PARROT 协议封装后写入 `ws_queue`

**MPP 编码器配置**：
- 编码格式：H.264 High Profile 或 H.265（CLI 可选）
- 码率控制：CBR，默认 2Mbps
- GOP 大小：fps × 2（默认 60）
- NALU 分片：MTU 大小（1500 字节），便于网络传输

**关键代码路径**：
- `src/rk_collector/mpp_encoder.c` — MPP 编码器封装层
- `src/rk_collector/video_capture.c` — V4L2 帧读取 → MPP 编码 → 入队

**USB 摄像头格式选择**：
- `V4L2_PIX_FMT_NV12`：YUV 4:2:0，MPP 编码器直接输入，推荐
- `V4L2_PIX_FMT_YUYV`：YUV 4:2:2，MPP 编码器也支持（--fmt yuyv 切换）

---

## 3. RK3568 采集端 — 音频采集

**技术栈**：C + ALSA (libasound)

**关键流程**：
1. 打开 ALSA 设备（USB 麦克风如 C920，或 I2S 麦克风阵列）
2. 配置：32kHz / 16-bit / stereo（C920 默认麦克风规格）
3. 每次读取 1024 帧（~34ms @ 32kHz）
4. 按 PARROT 协议封装后写入 `ws_queue`

**关键代码路径**：
- `src/rk_collector/audio_capture.c` — ALSA 初始化、PCM 读取循环
- 音频帧使用 `snd_pcm_readi()` 阻塞读取

---

## 4. RK3568 采集端 — WebSocket 推流

**技术栈**：C + libwebsockets

**连接模式**：Pi 2B 作为 WebSocket 客户端，连接 PC 端服务器。

**线程模型**：
```
main thread ──┬── video_capture_thread ──▶ write to ws_queue
              ├── audio_capture_thread ──▶ write to ws_queue
              └── ws_send_thread ◀─────── read from ws_queue
                                            │
                                            ▼
                                       WebSocket send
```

- 视频和音频采集各自独立线程，将帧数据写入无锁队列
- ws_send_thread 从队列读取并发送，保证单线程写 WebSocket
- 队列满时丢弃最旧的视频帧（保证实时性），音频帧不丢弃

**重连机制**：
- 连接断开后每 5s 尝试重连
- 重连成功后发送控制帧告知 PC 端重新开始录制会话

---

## 5. WebSocket 二进制协议

与 parrot-receiver 的 PARROT 协议类似，采用自定义二进制头部：

```
Byte offset:  0        4         5         6          8          12         16        18
            ┌────────┬─────────┬─────────┬──────────┬──────────┬──────────┬────────┬──────┐
            │  MAGIC (0x50415252, 4B)   │FRAME_TYPE │ VERSION  │  SEQ_NUM │ LENGTH   │  CRC   │ PAYLOAD │
            │         (big-endian)      │ (0x01/2/F)│  (1B)    │(2B, BE)  │(4B, BE)  │ (2B)    │ var len │
            └────────┴─────────┴─────────┴──────────┴──────────┴──────────┴────────┴──────┘
```

| 字段 | 字节偏移 | 长度 | 说明 |
|------|---------|------|------|
| MAGIC | 0 | 4 | 固定 0x50415252 ("PARR") |
| FRAME_TYPE | 4 | 1 | 0x01=H264 视频帧, 0x02=PCM 音频帧, 0xFF=控制帧 |
| VERSION | 5 | 1 | 协议版本，当前 0x01 |
| SEQ_NUM | 6 | 2 | 帧序列号（每类帧独立计数，uint16_t 大端） |
| TIMESTAMP | 8 | 4 | Unix 毫秒时间戳（uint32_t 大端） |
| LENGTH | 12 | 4 | payload 长度（字节，uint32_t 大端） |
| CRC16 | 16 | 2 | CRC16-CCITT 校验 |
| PAYLOAD | 18 | 变长 | H.264 NALU 或 PCM 数据 |

**控制帧**（FRAME_TYPE=0xFF）：
- `{"cmd": "start_session"}` — PC 开始新录制会话
- `{"cmd": "stop_session"}` — PC 停止当前录制
- `{"cmd": "heartbeat"}` — 心跳保活（每 30s）

协议详细文档写入 `docs/protocol.md`。

---

## 6. PC 接收端

**技术栈**：Python 3.12 + websockets + FFmpeg (subprocess)

**关键流程**：
1. 启动 WebSocket 服务器（默认端口 8765）
2. 接收 Pi 2B 连接，解析二进制帧
3. 按帧类型分流：
   - H264 帧 → 写入 FFmpeg stdin（通过 pipe 实时封装为 MP4）
   - PCM 帧 → 直接写入 WAV 文件（16-bit PCM）
4. 控制帧处理：收到 `start_session` 时创建新的录制文件

**文件命名**：
- `parrot_YYYYMMDD_HHMMSS.mp4` — 视频
- `parrot_YYYYMMDD_HHMMSS.wav` — 音频
- `parrot_YYYYMMDD_HHMMSS.json` — 元数据（时长、帧数、时间戳）

**FFmpeg 调用方式**：
```bash
ffmpeg -y -f h264 -i pipe:0 -c:v copy output.mp4
```
不需要解码，直接复制 H.264 流，CPU 开销极小。

**与 parrot-receiver 共存**：
- 不同端口（parrot-receiver: 8000, pc_collector: 8765）
- 不同协议版本（parrot-receiver 用音频专用协议，pc_collector 用音视频混合协议）
- 可以合并到同一个 Python 进程中监听两个端口，但初期保持独立更清晰

---

## 7. 数据分析工具

### 7.1 音频分析 (`tools/analyze/audio_analysis.py`)

- 从 WAV 文件提取特征：RMS、MFCC、过零率、频谱质心
- 输出 JSON 时间序列，便于后续训练
- 依赖：`librosa`, `numpy`, `scipy`

### 7.2 视频分析 (`tools/analyze/video_analysis.py`)

- 从 MP4 文件提取帧：运动检测（帧间差分）、光流
- 输出 JSON 时间序列，标注运动活跃时段
- 依赖：`opencv-python`, `numpy`

### 7.3 时间轴对齐 (`tools/analyze/sync_timeline.py`)

- 读取音频和视频的 JSON 时间序列
- 按时间戳对齐，生成联合标注文件
- 输出格式：`{"timestamp_ms": N, "audio_features": {...}, "video_features": {...}}`

---

## 8. 模型训练

### 8.1 数据集准备 (`tools/train/prepare_dataset.py`)

- 从对齐后的联合标注文件中提取样本
- 分类：parrot_call / human_voice / ambient_noise
- 按 80/10/10 分割 train/val/test
- 输出格式兼容 parrot-buddy 的 TinyML 训练流程

### 8.2 模型训练 (`tools/train/train_model.py`)

- 输入：对齐后的音频+视频特征
- 模型：轻量 CNN（音频 Log-Mel 输入）或 DS-CNN
- 输出：TensorFlow Lite 模型（供 ESP32 部署）
- 依赖：`tensorflow`, `scikit-learn`

---

## 9. 构建与部署

### RK3568 端构建

```bash
# 在 RK3568 上（Debian/Ubuntu 环境）
sudo apt install libwebsockets-dev libasound2-dev librockchip-mpp-dev cmake build-essential
mkdir build && cd build
cmake ..
make -j4
```

### PC 端安装

```bash
cd parrot-collector
pip install -r requirements.txt
python -m src.pc_collector --port 8765 --output ./recordings
```

### 使用流程

1. 启动 PC 端接收服务
2. 启动 RK3568 端采集程序（`./rk_collector --ws-host 192.168.1.101 --ws-port 8765`）
3. 数据自动保存到 PC 的 `recordings/` 目录
4. 用 `tools/analyze/` 分析数据
5. 用 `tools/train/` 训练模型

---

## 10. 验证方案

1. **单元测试**：protocol.c 的帧封装/解析、WAV/MP4 文件格式正确性
2. **集成测试**：Pi 2B 推流 → PC 接收 → 文件保存 → 用 ffplay/vlc 播放验证
3. **性能测试**：Pi 2B CPU 占用 < 70%，无丢帧（连续录制 1 小时）
4. **端到端**：录制 5 分钟鹦鹉活动视频，PC 端成功回放，分析工具提取特征
