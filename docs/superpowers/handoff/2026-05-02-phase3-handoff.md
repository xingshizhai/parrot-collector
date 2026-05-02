# Phase 3 开发交接文档

**日期：** 2026-05-02  
**分支：** `develop`（比 `origin/develop` 领先 42 commits）  
**当前状态：** Phase 3.1+3.2 后端全部完成；Phase 3.3（Web 前端）和 Task 11（RK3568 部署）待执行

---

## 1. 已完成内容（Phase 3.1+3.2）

### 新增/修改的关键文件

| 文件 | 状态 | 说明 |
|------|------|------|
| `shared/app_config.py` | ✅ 新增 | 统一配置，从 `parrot.config.json` 读取，支持 `PARROT_CONFIG` 环境变量覆盖 |
| `parrot.config.json` | ✅ 新增 | 项目根目录，默认配置文件 |
| `shared/protocol.py` | ✅ 修改 | 新增 `FrameType.MEDIA = 0x03`（MPEG-TS），VIDEO/AUDIO 标记废弃 |
| `shared/protocol.py` (C) | ✅ 修改 | `src/rk_collector/protocol.h` 新增 `PARROT_TYPE_MEDIA 0x03` |
| `services/collector/recorder.py` | ✅ 重写 | 写 `.ts` → FFmpeg remux → `.mp4`，去掉旧的 FFmpeg pipe + WAV |
| `services/collector/ws_receiver.py` | ✅ 修改 | 处理 MEDIA 帧，camera_open 状态，camera_closed 响应 |
| `services/collector/main.py` | ✅ 修改 | 新增 `/stream.mjpeg` MJPEG 推流端点，改用 app_config |
| `services/processor/main.py` | ✅ 修改 | 改用 app_config |
| `services/web_backend/main.py` | ✅ 修改 | 改用 app_config，新增 `/api/config/disk` |
| `services/web_backend/aggregator.py` | ✅ 修改 | 改用 app_config |
| `services/web_backend/routers/segments.py` | ✅ 修改 | 改用 app_config |
| `services/web_backend/config.py` | ✅ 删除 | 由 `shared/app_config.py` 替代 |
| `src/rk_collector/ffmpeg_capture.c/h` | ✅ 新增 | fork FFmpeg，读 MPEG-TS stdout，封装 MEDIA 帧入 ws_queue |
| `src/rk_collector/main.c` | ✅ 重写 | 3线程 → 2线程（ffmpeg_capture + ws_send） |
| `src/rk_collector/ws_client.c` | ✅ 修改 | 新增 `close_camera` 命令处理，`status_report` 包含 `camera_open` |
| `src/rk_collector/video_capture.c` | ✅ 删除 | |
| `src/rk_collector/audio_capture.c` | ✅ 删除 | |
| `src/rk_collector/mpp_encoder.c/h` | ✅ 删除 | |
| `CMakeLists.txt` | ✅ 修改 | 移除 MPP/ALSA 依赖，改用 ffmpeg_capture.c |

### 测试状态
```
pytest tests/ services/ -q  →  33 passed, 4 skipped
```

---

## 2. 待完成内容

### Task 11：RK3568 部署验证（需要设备在线）

**设备：** RK3568 EVB2（目前离线，IP: 192.168.1.222 WiFi / 192.168.1.131 LAN）  
**账号：** ido / 123456  
**执行命令：**
```bash
# 编译并部署
./scripts/build.sh rk3568 ido@192.168.1.222

# 停止旧服务，部署新二进制
sshpass -p '123456' ssh -o PreferredAuthentications=password ido@192.168.1.222 '
sudo systemctl stop rk-collector
sudo cp /home/ido/parrot-collector/build/rk3568/rk_collector /opt/rk-collector/
sudo systemctl start rk-collector
sleep 3
sudo journalctl -u rk-collector -n 15 --no-pager
'

# 验证连接
curl -s http://localhost:8100/status | python3 -m json.tool
```

**期望结果：** 日志出现 `ffmpeg_capture: starting FFmpeg capture` 和 `FFmpeg PID`，`/status` 返回 `connected: true`。

**注意：** 旧版 rk_collector 二进制在 `/opt/rk-collector/`，可以用旧版继续采集（向后兼容旧 VIDEO/AUDIO 帧），但新版才支持 MPEG-TS 单文件录制。

---

### Phase 3.3：Web 前端（完整计划见下方）

**计划文件：** `docs/superpowers/plans/2026-05-02-phase3.3-web.md`  
**执行方式：** `superpowers:subagent-driven-development`

**任务列表（8 个）：**

| Task | 内容 | 依赖 | 状态 |
|------|------|------|------|
| 13 | `services/web_backend/routers/media.py` — 媒体库后端 API | Phase 3.1+3.2 ✅ | ⏳ 待执行 |
| 14 | `routers/segments.py` 加音频代理 `/api/segments/{id}/audio` | Task 13 | ⏳ 待执行 |
| 15 | `MjpegPlayer.jsx` + `AudioMeter.jsx` 组件 | Phase 3.1+3.2 ✅ | ⏳ 待执行 |
| 16 | `Collect.jsx` 采集控制页 | Task 15 | ⏳ 待执行 |
| 17 | `VideoPlayer.jsx` + `MediaLibrary.jsx` | Task 13 | ⏳ 待执行 |
| 18 | `Config.jsx` 更新 — data_dir + 磁盘用量 | Phase 3.1+3.2 ✅ | ⏳ 待执行 |
| 19 | `AppLayout.jsx` + `App.jsx` — 注册 7 个页面路由 | Tasks 15-18 | ⏳ 待执行 |
| 20 | 全量测试 + 重启服务验证 | Task 19 | ⏳ 待执行 |

---

## 3. 架构现状

### 运行中的服务（PC 192.168.1.123）
```
collector-service   :8100  (手动运行，需重启以加载新代码)
processor-service   :8101  (手动运行)
web-backend         :8000  (手动运行)
```

**重启命令：**
```bash
kill $(pgrep -f "uvicorn services") 2>/dev/null; sleep 1

python -m uvicorn services.collector.main:app  --host 0.0.0.0 --port 8100 > /tmp/collector.log  2>&1 &
python -m uvicorn services.processor.main:app  --host 0.0.0.0 --port 8101 > /tmp/processor.log 2>&1 &
python -m uvicorn services.web_backend.main:app --host 0.0.0.0 --port 8000 > /tmp/web.log       2>&1 &
```

### GPU 工作站（192.168.1.88，账号 aladdin / tidpid）
```
training-service    :8200  (手动运行)
llm-service         :8201  (手动运行)
Ollama              :11434 (已有)
```

### 数据目录
- 默认：`./recordings`（由 `parrot.config.json` 的 `data_dir` 字段控制）
- 数据库：`{data_dir}/parrot.db`

---

## 4. 重要设计决策（供后续 Agent 参考）

### MPEG-TS 流程
```
RK3568 FFmpeg → stdout MPEG-TS → ws_client.c 读取 4KB 块
  → PARROT MEDIA 帧（0x03）→ WebSocket → PC collector-service
  → SessionRecorder.write_media() → .ts 文件
  → session 结束 → ffmpeg -c copy → .mp4
```

### 向后兼容
- 旧版 rk_collector（VIDEO 0x01 + AUDIO 0x02 帧）连接时，PC 端会接收但不写入（`total_video/audio_frames` 计数但不调用 write_media）
- 新版才会产生 MPEG-TS .mp4 文件

### 摄像头控制语义
- `start_capture`：fork FFmpeg，开始推流
- `stop_capture`：暂停写入队列（FFmpeg 继续跑，便于快速重启）
- `close_camera`：kill FFmpeg 进程，V4L2 fd 释放

### parrot.config.json
所有 PC 服务共用，不使用环境变量（除 `PARROT_CONFIG` 用于指定配置文件路径）。
修改后需重启相应服务生效。

---

## 5. 下一步执行指令

**如果 RK3568 已上线，执行 Task 11：**
```bash
./scripts/build.sh rk3568 ido@192.168.1.222
sshpass -p '123456' ssh -o PreferredAuthentications=password ido@192.168.1.222 \
    'sudo systemctl stop rk-collector && \
     sudo cp /home/ido/parrot-collector/build/rk3568/rk_collector /opt/rk-collector/ && \
     sudo systemctl start rk-collector && sleep 3 && \
     sudo journalctl -u rk-collector -n 10 --no-pager'
```

**继续 Phase 3.3 Web 前端：**
```
使用 superpowers:subagent-driven-development
计划文件：docs/superpowers/plans/2026-05-02-phase3.3-web.md
从 Task 13 开始
```

**全部完成后合并：**
```
使用 superpowers:finishing-a-development-branch
```
