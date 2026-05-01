# 采集模块重设计规格文档

**日期：** 2026-05-02
**状态：** 已批准，待实现
**背景：** Phase 2 完成后发现三个问题：（1）音视频分开存储导致时间不同步；（2）Web 无独立采集页面，控制功能弱；（3）数据目录硬编码，无法使用 NAS 存储。本次重设计一次性解决。

---

## 1. 目标

- RK3568 端用 FFmpeg 统一采集编码，输出 MPEG-TS（含 H.264 + AAC），一路流传送到 PC
- PC 存储单个包含音视频的 MP4 文件，音视频同步由 FFmpeg 保证
- 数据目录完全可配置（支持 `/media/nas` 等外部存储）
- Web 新增独立「采集」页面，含 MJPEG 实时预览、完整控制面板
- 停止采集时真正关闭摄像头（kill FFmpeg 进程，释放 V4L2 fd）

---

## 2. 架构变化

### 2.1 RK3568 — FFmpeg 替代 C 端编码器

**现有架构（废弃）：**
```
main.c → 3 线程：
  video_capture.c  (V4L2 + MPP H.264)
  audio_capture.c  (ALSA PCM)
  ws_client.c      (发送 VIDEO/AUDIO PARROT 帧)
```

**新架构（2 线程）：**
```
main.c → 2 线程：
  ffmpeg_capture.c  (fork FFmpeg，读 stdout MPEG-TS)
  ws_client.c       (发送 MEDIA PARROT 帧)
```

FFmpeg 命令（由 `ffmpeg_capture.c` 构建并 fork）：
```bash
ffmpeg \
  -f v4l2 -framerate 25 -video_size 1280x720 -i /dev/video10 \
  -f alsa -ar 32000 -ac 2 -i hw:2,0 \
  -c:v h264_v4l2m2m -b:v 2M -g 50 \
  -c:a aac -b:a 128k \
  -f mpegts \
  pipe:1
```

`ffmpeg_capture.c` 从 FFmpeg stdout 每次读取 4096 字节，封装为 MEDIA 帧，压入 `ws_queue`。

### 2.2 PARROT 协议新帧类型

| 类型 | 值 | 说明 |
|------|----|------|
| MEDIA | 0x03 | MPEG-TS 片段（含 A/V，新增） |
| VIDEO | 0x01 | **废弃**，保留向后兼容解析 |
| AUDIO | 0x02 | **废弃**，保留向后兼容解析 |
| CONTROL | 0xFF | JSON 控制帧，不变 |

MEDIA 帧 payload：FFmpeg 输出的原始 MPEG-TS 字节块（约 4KB/块）。
PC 端顺序写入 `.ts` 文件，无需解析内容。

### 2.3 控制命令更新

| 命令 | 行为 |
|------|------|
| `start_capture` | fork FFmpeg 进程，开始 MPEG-TS 推流 |
| `stop_capture` | 暂停写入 ws_queue（FFmpeg 继续运行，便于快速重启） |
| `close_camera` | kill FFmpeg 进程，摄像头 fd 自动释放 |

响应命令（设备 → PC）：
- `capture_started`：FFmpeg 成功启动，首个 MEDIA 帧已发送
- `capture_stopped`：暂停确认
- `camera_closed`：FFmpeg 进程已退出

**停止采集完整流程：**
```
Web "停止" →  POST /control {cmd:"stop_capture"}
           →  POST /control {cmd:"close_camera"}
           ←  camera_closed 响应
           →  状态：camera_open=false，采集按钮可用
```

**开始采集完整流程：**
```
Web "开始" →  POST /control {cmd:"start_capture"}
           →  fork FFmpeg（重新打开设备）
           ←  capture_started 响应
           →  状态：camera_open=true，采集中
```

---

## 3. PC 端改动

### 3.1 recorder.py — 大幅简化

**废弃：**
- FFmpeg 子进程（仅视频管道）
- Python `wave` 模块（仅音频）
- 分开的 `.mp4` 和 `.wav` 文件

**新逻辑：**
```python
class SessionRecorder:
    # 写入阶段：直接写 .ts 文件
    def write_media(self, payload: bytes):
        self.ts_file.write(payload)

    # 关闭阶段：remux .ts → .mp4（stream copy，极快）
    def close(self) -> dict:
        self.ts_file.close()
        # ffmpeg -i session.ts -c copy -movflags +faststart session.mp4
        subprocess.run([FFMPEG_BIN, "-i", ts_path, "-c", "copy",
                        "-movflags", "+faststart", mp4_path])
        os.remove(ts_path)  # 删除临时 .ts
        return {"file_mp4": mp4_path, ...}
```

**JPEG 预览提取（用于 MJPEG 流）：**
从最新收到的 MPEG-TS 片段中，用 FFmpeg pipe 解码出一帧 JPEG：
```bash
ffmpeg -f mpegts -i pipe:0 -vframes 1 -f image2 -c:v mjpeg pipe:1
```

### 3.2 ws_receiver.py

- 处理 `0x03 MEDIA` 帧：`recorder.write_media(frame.payload)`
- 处理 `camera_closed` JSON 响应：更新 `state.camera_open = False`
- `CollectorState` 新增 `camera_open: bool = False` 字段

### 3.3 collector-service — 新增 MJPEG 端点

```python
@app.get("/stream.mjpeg")
async def mjpeg_stream():
    """multipart/x-mixed-replace MJPEG 推流。
    每收到新 MEDIA 帧时，提取 JPEG 推送给所有订阅者。
    帧率约等于 IDR 帧间隔（GOP=50，25fps → ~2fps）。
    """
```

前端用 `<img src="/api/stream.mjpeg">` 直接显示，浏览器原生支持。

### 3.4 protocol.py — 新增 MEDIA 帧类型

```python
class FrameType(IntEnum):
    VIDEO   = 0x01  # 废弃，保留向后兼容
    AUDIO   = 0x02  # 废弃，保留向后兼容
    MEDIA   = 0x03  # 新增：MPEG-TS 片段
    CONTROL = 0xFF
```

---

## 4. 可配置数据目录

### 4.1 环境变量

| 服务 | 变量 | 默认值 |
|------|------|--------|
| collector-service | `DATA_DIR` | `./recordings` |
| processor-service | `DATA_DIR` | `./recordings` |
| web-backend | `DATA_DIR` | `./recordings` |

### 4.2 存储路径规则

```
$DATA_DIR/
  YYYY/MM/DD/
    parrot_<session_id>.mp4    # 最终文件（含 A/V）
    parrot_<session_id>.json   # 元数据
    segments/<session_id>/     # 切割片段（processor 写入）
models/                        # 训练模型（training 写入）
```

### 4.3 NAS 使用方式

```bash
# PC 端挂载 NAS
mount -t nfs nas.local:/parrot /media/nas

# 启动服务时指定
DATA_DIR=/media/nas python -m uvicorn services.collector.main:app ...
```

GPU 工作站通过 NFS 挂载同一 `$DATA_DIR`，processor/training 服务配置相同路径即可。

### 4.4 Web Config 页面

Config 页新增 `DATA_DIR` 输入框，保存到 `config.json`，显示当前目录磁盘使用量（`df -h`）。

---

## 5. Web 前端改动

### 5.1 导航结构（6 个页面）

| 页面 | 路由 | 说明 |
|------|------|------|
| 仪表盘 | `/` | 概览，不变 |
| **采集** | `/collect` | **新增** |
| 录制会话 | `/sessions` | 不变 |
| 片段库 | `/segments` | 不变 |
| 训练 | `/training` | 不变 |
| 系统设置 | `/config` | 增加 DATA_DIR 配置 |

### 5.2 采集页面布局

```
┌─────────────────────────────────────┬─────────────────┐
│  MJPEG 预览区（MjpegPlayer）         │  控制面板        │
│  <img src="/api/stream.mjpeg">       │  ┌─────────────┐ │
│                                     │  │ 采集控制     │ │
│  ┌──────────────────────────────┐   │  │ [开始] [停止]│ │
│  │ 音频电平条（AudioMeter）      │   │  │ 摄像头状态   │ │
│  └──────────────────────────────┘   │  ├─────────────┤ │
│                                     │  │ 当前 Session│ │
│  叠加信息：分辨率/fps/码率           │  │ 帧数/时长   │ │
└─────────────────────────────────────┴─┴─────────────────┘
```

### 5.3 新增组件

**`MjpegPlayer.jsx`**
```jsx
// 核心：简单 img 标签，浏览器原生处理 MJPEG
<img src="/api/stream.mjpeg"
     style={{ width: '100%', objectFit: 'contain' }}
     onError={() => setError(true)} />
```
- 连接断开时自动重连（设置 `src` 触发）
- 显示连接状态覆盖层

**`AudioMeter.jsx`**
- 订阅 SSE，实时显示 `audio_level_db`
- 水平进度条，-60dBFS 到 0dBFS，颜色区分（绿/黄/红）

### 5.4 修改文件

- `AppLayout.jsx`：侧边栏新增「📷 采集」菜单项
- `App.jsx`：注册 `/collect` 路由，import Collect 组件
- `Config.jsx`：新增 DATA_DIR 输入框 + 磁盘用量显示

---

## 6. 文件改动清单

### RK3568 C 代码

| 文件 | 操作 |
|------|------|
| `src/rk_collector/video_capture.c` | 删除 |
| `src/rk_collector/audio_capture.c` | 删除 |
| `src/rk_collector/mpp_encoder.c/h` | 删除 |
| `src/rk_collector/ffmpeg_capture.c` | 新增 |
| `src/rk_collector/main.c` | 修改（3线程→2线程） |
| `src/rk_collector/ws_client.c` | 修改（close_camera 命令） |
| `src/rk_collector/protocol.h` | 修改（MEDIA 帧类型） |
| `src/rk_collector/config.h` | 修改（移除 MPP/视频格式参数） |
| `CMakeLists.txt` | 修改（移除 MPP，移除 ALSA） |

### Python 服务

| 文件 | 操作 |
|------|------|
| `shared/protocol.py` | 修改（MEDIA 帧类型） |
| `services/collector/recorder.py` | 重写 |
| `services/collector/ws_receiver.py` | 修改（MEDIA 帧 + camera_open 状态） |
| `services/collector/main.py` | 修改（/stream.mjpeg 端点） |
| `services/collector/config.py` | 修改（DATA_DIR） |
| `services/web_backend/config.py` | 修改（DATA_DIR） |
| `services/web_backend/routers/sessions.py` | 修改（DATA_DIR 透传） |

### React 前端

| 文件 | 操作 |
|------|------|
| `web/src/pages/Collect.jsx` | 新增 |
| `web/src/components/MjpegPlayer.jsx` | 新增 |
| `web/src/components/AudioMeter.jsx` | 新增 |
| `web/src/components/AppLayout.jsx` | 修改（新菜单项） |
| `web/src/App.jsx` | 修改（/collect 路由） |
| `web/src/pages/Config.jsx` | 修改（DATA_DIR 配置） |

---

## 7. 实现分阶段建议

### Phase 3.1：协议 + 录制器（先跑通数据流）
1. `shared/protocol.py` 新增 MEDIA 帧
2. `recorder.py` 重写（写 .ts + remux）
3. `ws_receiver.py` 处理 MEDIA 帧
4. C 端 `ffmpeg_capture.c` + `protocol.h` 更新

### Phase 3.2：控制 + 存储配置
5. C 端 `close_camera` 命令 + `ws_client.c`
6. `DATA_DIR` 配置贯通各服务
7. `/stream.mjpeg` 端点

### Phase 3.3：Web 采集页
8. `MjpegPlayer.jsx` + `AudioMeter.jsx`
9. `Collect.jsx` 页面
10. `Config.jsx` 更新 + 路由注册

---

## 8. 已知约束

| 事项 | 决策 |
|------|------|
| h264_v4l2m2m 可用性 | RK3568 Linux 5.10 内核支持，已在设备上验证 |
| MPEG-TS 片段大小 | 4096 bytes/块，约 4KB per WebSocket 消息，与现有 ws_queue 兼容 |
| stop_capture vs close_camera | stop 只暂停入队，close 才 kill FFmpeg。快速切换只需 stop/start 不需 close |
| 向后兼容 | VIDEO/AUDIO 帧类型保留解析，不发送。旧版 rk_collector 连接时 PC 正常接收 |
| .ts 临时文件 | 录制期间保存在 DATA_DIR，session 关闭后 remux 为 .mp4 并删除 |
| 磁盘空间 | .ts 与 .mp4 空间相近（remux 不重新编码），峰值时临时需双倍但很短暂 |
