# Parrot Collector — 后端重设计规格文档

**日期：** 2026-05-01  
**状态：** 已批准，待实现  
**背景：** 现有系统完成了 Phase 1 验证（RK3568 + C920 采集、MPP 硬件编码、PC 端接收录制、分析工具链），本次重设计将其升级为模块化、可扩展的生产架构。

---

## 1. 目标与原则

**目标：**
- 将现有脚本式工具链升级为独立微服务，各服务通过 REST API 通信
- Web 管理系统统一管理所有模块（设备配置、录制监控、数据处理、训练、标注）
- 充分利用局域网 GPU 工作站资源（训练、LLM 推理）
- 系统模块化良好，后期可平滑增加新设备、新分析算法、新模型类型

**原则：**
- 各服务语言无关，通过 HTTP REST + SSE 通信
- 前端只调用 web-backend，不直接调用其他服务
- 长任务统一用 `job_id` + SSE 推进度
- 现有采集端（rk_collector C 程序）保持不变

---

## 2. 部署拓扑

| 节点 | IP | 硬件 | 职责 |
|------|----|------|------|
| RK3568 | 192.168.1.131 | Cortex-A55×4, MPP H.264, C920 | 音视频采集 |
| Ubuntu PC | 192.168.1.123 | x86_64，无 GPU | 接收/存储/处理/Web |
| GPU 工作站 | 192.168.1.88 | 2× RTX 2080 Ti (22GB) | 训练/LLM 推理 |

---

## 3. 服务架构

```
┌─────────────────────────────────────────────────────────────────────────┐
│ Browser — React App                                                     │
│   → HTTP/SSE → web-backend :8000                                        │
└────────────────────────────────┬────────────────────────────────────────┘
                                 │ REST + SSE
┌────────────────────────────────▼────────────────────────────────────────┐
│ Ubuntu PC (192.168.1.123)                                               │
│                                                                         │
│  web-backend :8000  ──────────────────────────────────────────────────  │
│    FastAPI 编排层，聚合各服务 API，合并 SSE 事件流，服务 React 静态资源  │
│                │                   │                                    │
│         ┌──────▼──────┐    ┌───────▼──────┐    ┌────────────────────┐  │
│         │  collector  │    │  processor   │    │  shared/           │  │
│         │  :8100      │    │  :8101       │    │   db.py (SQLite)   │  │
│         │             │    │              │    │   protocol.py      │  │
│         │ WS←RK3568   │    │ 特征提取     │    └────────────────────┘  │
│         │ 录制MP4/WAV │    │ 静音切割     │                            │
│         │ 设备控制API │    │ 音视频同步   │    recordings/ (文件系统)   │
│         └─────────────┘    └──────────────┘    models/                 │
└────────────────────────────────────────────────────────────────────────-┘
                 │ REST + SSE (LAN)
┌────────────────▼────────────────────────────────────────────────────────┐
│ GPU 工作站 (192.168.1.88)                                               │
│                                                                         │
│  training-service :8200     llm-service :8201     Ollama :11434        │
│  CNN/TinyML 训练             批量 LLM 标注          本地模型推理         │
│  TFLite/ONNX 导出            Whisper 转写           (已有)              │
│  2× 2080Ti CUDA             调用 Ollama API                            │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 4. 各服务定义

### 4.1 collector-service（PC :8100）
**语言：** Python (FastAPI)  
**职责：** PARROT v1 WebSocket 接收、FFmpeg 录制 MP4/WAV、设备控制  
**重构自：** `src/pc_collector/`  
**端口说明：** :8100 同时承载 HTTP REST API 和 WebSocket（路径 `/ws`）。rk_collector 的 `--ws-port` 从 8765 更新为 8100，现有 8765 端口废弃。  
**关键行为：** 录制结束时自动向 processor-service 发 POST /jobs/analyze

### 4.2 processor-service（PC :8101）
**语言：** Python (FastAPI)  
**职责：** 音频特征提取、静音切割分段、音视频时间轴对齐、任务队列  
**重构自：** `tools/analyze/`  
**关键行为：** 以线程池运行分析任务，通过 SSE 推送进度

### 4.3 web-backend（PC :8000）
**语言：** Python (FastAPI)  
**职责：** 前端唯一入口，聚合各服务数据，统一 SSE 事件总线，服务 React 静态文件  
**新建**

### 4.4 training-service（GPU :8200）
**语言：** Python (FastAPI + PyTorch/TensorFlow)  
**职责：** CNN/TinyML 模型训练，数据集准备，TFLite/ONNX 导出  
**重构自：** `tools/train/`  
**关键行为：** 从 PC 共享存储（NFS 或 rsync）读取数据集，训练完成后模型文件写回 PC

### 4.5 llm-service（GPU :8201）
**语言：** Python (FastAPI)  
**职责：** 批量 LLM 标注，Whisper 语音转文字，调用 Ollama REST API  
**重构自：** `tools/train/llm_classify.py`  
**关键行为：** 标注结果通过调用 `POST web-backend/api/segments/{id}/label` 写回 PC，不直接访问 DB，保持服务边界清晰

---

## 5. 通用 API 约定

所有服务遵循统一规范：

```
# 健康检查
GET /health → {"ok": true, "version": "1.0", "service": "<name>"}

# 异步任务模式
POST /jobs/<type>  body: {params}  → {"job_id": "uuid", "status": "queued"}
GET  /jobs/<id>                    → {"job_id", "status", "progress": 0-100, "result_json", "error"}
POST /jobs/<id>/cancel             → {"ok": true}

# 任务状态枚举
status: queued | running | done | failed

# 错误格式
{"error": "描述", "code": 400}

# SSE 实时进度（每个服务都有）
GET /events  → text/event-stream
  event: job_update
  data: {"job_id":"...", "status":"running", "progress":42, "stage":"extracting_mfcc"}
```

---

## 6. 各服务 API 端点

### 6.1 collector-service :8100

| 方法 | 路径 | 说明 |
|------|------|------|
| WS | /ws | RK3568 推流入口 (PARROT v1) |
| GET | /status | 设备连接状态、当前 session、采集状态 |
| POST | /control | 发控制命令 {cmd: start\|stop\|set_config, ...} |
| GET | /sessions | 录制会话列表 ?page=&limit= |
| GET | /sessions/{id} | 会话详情（帧数、时长、文件路径） |
| GET | /sessions/{id}/preview.jpg | 最新视频帧 JPEG |
| DEL | /sessions/{id} | 删除会话及文件 |
| SSE | /events | connected / frame_stats / session_start / session_end |

### 6.2 processor-service :8101

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | /jobs/analyze | {session_id} → 音频特征 + 视频运动提取 |
| POST | /jobs/segment | {session_id, threshold_db?, min_silence_s?} → 静音切割 |
| POST | /jobs/sync | {session_id} → 音视频时间轴对齐 |
| GET | /jobs | 任务列表 ?session_id= |
| GET | /jobs/{id} | 任务状态 + 进度 + 结果摘要 |
| GET | /segments | 片段列表 ?session_id= ?label= |
| GET | /segments/{id}/audio | 返回片段 WAV 文件 |
| SSE | /events | job_update {job_id, progress, stage} |

### 6.3 training-service :8200

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | /jobs/train | {dataset_id, model_type: cnn\|tinyml, epochs, gpu_ids?} |
| GET | /jobs/{id} | 训练进度 + loss/acc 曲线数据点列表 |
| POST | /jobs/{id}/cancel | 取消训练 |
| GET | /models | 已训练模型列表（含评估指标） |
| GET | /models/{id}/download | 下载 .tflite / .onnx |
| GET | /datasets | 可用数据集列表 |
| GET | /gpu/status | GPU 使用率、显存、温度（两卡） |
| SSE | /events | epoch / loss / val_acc 实时推送 |

### 6.4 llm-service :8201

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | /jobs/label | {segment_ids[], model, prompt_template?} → 批量标注 |
| POST | /jobs/transcribe | {segment_ids[], whisper_model} → 语音转文字 |
| GET | /jobs/{id} | 标注进度 + 结果预览 |
| GET | /models | Ollama 可用模型列表 |
| POST | /models/pull | {model_name} → 拉取新模型 |
| SSE | /events | {done, total, current_label} |

### 6.5 web-backend :8000（前端唯一入口）

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /api/dashboard | 聚合：设备状态 + 最近任务 + 存储用量 + GPU 状态 |
| GET | /api/devices | 已注册设备列表及连接状态 |
| POST | /api/devices/{id}/control | 透传控制命令到指定设备 |
| GET | /api/sessions | 聚合 session + 处理状态 + 片段数 |
| POST | /api/sessions/{id}/reprocess | 重新触发分析 |
| GET | /api/segments | 片段浏览，支持标签/日期/置信度过滤 |
| POST | /api/segments/{id}/label | 人工修正标签 {label, note?} |
| POST | /api/jobs/label | 触发 LLM 批量标注（转发 llm-service） |
| POST | /api/jobs/train | 触发训练（转发 training-service） |
| GET | /api/jobs | 所有服务任务聚合列表 |
| GET | /api/models | 已训练模型列表 + 下载链接 |
| GET | /api/config | 系统配置（服务地址、默认参数） |
| POST | /api/config | 更新配置 |
| SSE | /api/events | 合并所有子服务事件流，前端唯一订阅点 |

---

## 7. 数据库 Schema

数据库：SQLite，位于 PC 主机 `recordings/parrot.db`

### 新增表

**devices**
```sql
CREATE TABLE devices (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL,
  type        TEXT NOT NULL,          -- rk3568 | esp32
  last_seen   DATETIME,
  config_json TEXT                    -- 设备配置 JSON 快照
);
```

**jobs**
```sql
CREATE TABLE jobs (
  job_id      TEXT PRIMARY KEY,
  type        TEXT NOT NULL,          -- analyze | segment | label | train
  service     TEXT NOT NULL,          -- processor | llm | training
  status      TEXT NOT NULL DEFAULT 'queued',
  progress    INTEGER DEFAULT 0,
  params_json TEXT,
  result_json TEXT,
  error       TEXT,
  created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
  finished_at DATETIME
);
CREATE INDEX idx_jobs_status ON jobs(status);
CREATE INDEX idx_jobs_created ON jobs(created_at);
```

**models**
```sql
CREATE TABLE models (
  model_id     TEXT PRIMARY KEY,
  name         TEXT NOT NULL,
  type         TEXT NOT NULL,         -- cnn | tinyml
  job_id       TEXT REFERENCES jobs(job_id),
  accuracy     REAL,
  val_loss     REAL,
  dataset_size INTEGER,
  labels_json  TEXT,
  file_tflite  TEXT,
  file_onnx    TEXT,
  created_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
  notes        TEXT
);
```

### 扩展现有表

**sessions** 新增字段：
```sql
ALTER TABLE sessions ADD COLUMN device_id TEXT REFERENCES devices(id);
ALTER TABLE sessions ADD COLUMN file_mp4 TEXT;
ALTER TABLE sessions ADD COLUMN file_wav TEXT;
ALTER TABLE sessions ADD COLUMN process_status TEXT DEFAULT 'pending';
-- process_status: pending | processing | done | failed
```

**segments** 新增字段：
```sql
ALTER TABLE segments ADD COLUMN label_source TEXT;   -- human | llm | rule | model
ALTER TABLE segments ADD COLUMN label_confidence REAL;
ALTER TABLE segments ADD COLUMN llm_transcript TEXT;
ALTER TABLE segments ADD COLUMN reviewed BOOLEAN DEFAULT 0;
```

---

## 8. 数据处理流水线

**混合模式：分析自动、标注/训练手动**

```
① 录制结束 (session_end 事件)
   └─ collector → POST processor/jobs/analyze {session_id}  [自动]

② 特征提取完成
   └─ processor → POST processor/jobs/segment {session_id}  [自动]

③ 切割完成，片段写入 DB (process_status = done)
   └─ Web UI 显示"待标注"队列                               [等待人工决策]

④ 人工在 Web UI 触发 LLM 批量标注
   └─ web-backend → POST llm/jobs/label {segment_ids[]}     [手动]

⑤ LLM 标注结果写回 DB，人工在片段库确认/修正

⑥ 人工在 Web UI 触发训练
   └─ web-backend → POST training/jobs/train {dataset_id}   [手动]

⑦ 训练完成，模型文件写回 PC models/，注册到 models 表
```

---

## 9. 项目目录结构

```
parrot-collector/
├── src/rk_collector/          # 保留不变（C 采集端）
│
├── services/                  # 后端微服务
│   ├── collector/             # Python, :8100（重构自 src/pc_collector/）
│   │   ├── main.py
│   │   ├── ws_receiver.py
│   │   ├── recorder.py
│   │   ├── device_control.py
│   │   └── events.py
│   ├── processor/             # Python, :8101（重构自 tools/analyze/）
│   │   ├── main.py
│   │   ├── job_runner.py
│   │   ├── audio_analysis.py
│   │   ├── segmentation.py
│   │   └── sync_timeline.py
│   ├── web-backend/           # Python FastAPI, :8000（新建）
│   │   ├── main.py
│   │   ├── routers/
│   │   │   ├── devices.py
│   │   │   ├── sessions.py
│   │   │   ├── segments.py
│   │   │   ├── jobs.py
│   │   │   └── models.py
│   │   ├── aggregator.py      # 聚合各服务数据
│   │   └── event_bus.py       # 合并各服务 SSE → 前端
│   ├── training/              # Python, :8200（重构自 tools/train/，部署到 GPU 工作站）
│   │   ├── main.py
│   │   ├── trainer.py
│   │   ├── dataset.py
│   │   └── exporter.py
│   └── llm/                   # Python, :8201（重构自 tools/train/llm_classify.py）
│       ├── main.py
│       ├── labeler.py
│       └── transcriber.py
│
├── web/                       # React 前端（新建）
│   ├── src/
│   │   ├── pages/             # Dashboard / Sessions / Segments / Training / Config
│   │   ├── components/        # DeviceCard / JobProgress / AudioPlayer / LabelEditor
│   │   └── api/               # Axios 客户端
│   ├── package.json
│   └── vite.config.js
│
├── shared/                    # 各 Python 服务共用（新建）
│   ├── db.py                  # SQLAlchemy 模型（现有 tools/common/db.py 升级）
│   └── protocol.py            # PARROT v1 协议（现有）
│
├── deploy/
│   ├── docker-compose.yml     # PC 端服务编排（可选）
│   ├── install-pc.sh          # PC 端一键安装
│   ├── install-gpu.sh         # GPU 工作站安装
│   └── systemd/               # 各服务 systemd 单元文件
│
└── scripts/
    └── build.sh               # 现有构建脚本
```

---

## 10. Web 前端页面

**框架：** React + Ant Design + Vite  
**状态管理：** React Query（数据获取）+ Zustand（全局状态）  
**实时：** 单一 SSE 连接到 `web-backend /api/events`

### 页面列表

| 页面 | 路径 | 核心功能 |
|------|------|----------|
| 仪表盘 | / | 设备状态 + 实时预览 + 进行中任务 + GPU 状态 |
| 录制会话 | /sessions | 会话列表 + 筛选 + 状态 + 重新处理 |
| 片段库 | /segments | 标签过滤 + 波形播放 + 人工标注/修正 |
| 训练 | /training | 训练任务管理 + loss 曲线 + 模型列表 |
| 系统设置 | /config | 服务地址配置 + 连通性检测 |

### 侧边栏（始终可见）
- 设备列表（连接状态实时更新）
- 快速操作（开始/停止采集、触发 LLM 标注）
- 所有服务健康状态

---

## 11. 实现分阶段建议

### Phase 2.1：服务化基础（先跑通骨架）
1. `shared/db.py` — 升级 SQLAlchemy 模型，新增三张表
2. `services/collector/` — 重构现有 pc_collector 为 FastAPI 服务
3. `services/web-backend/` — 搭建骨架，代理 collector API
4. `web/` — React 骨架 + Dashboard 页（接 web-backend）

### Phase 2.2：处理流水线
5. `services/processor/` — 重构分析工具为服务，实现任务队列 + SSE
6. 自动触发：collector session_end → processor analyze

### Phase 2.3：GPU 服务
7. `services/training/` — 训练服务，部署到 GPU 工作站
8. `services/llm/` — LLM 标注服务，对接 Ollama

### Phase 2.4：Web 完整功能
9. Sessions / Segments / Training / Config 页面
10. 人工标注界面，LLM 批量标注触发

---

## 12. 已知约束与决策记录

| 事项 | 决策 |
|------|------|
| 服务间通信 | REST + SSE，不引入消息队列（规模不需要） |
| 数据库 | 保持 SQLite，不迁移 PostgreSQL（单机足够） |
| 文件共享（PC↔GPU） | 训练服务通过 NFS 挂载读取 PC 数据集（`/mnt/parrot-data`）；训练完成后模型文件写到同一 NFS 路径下的 `models/` |
| 鉴权 | Phase 2 暂不实现，局域网内部使用 |
| 容器化 | docker-compose.yml 提供，但不强制；systemd 是主要部署方式 |
| rk_collector | C 程序保持不变，systemd 服务配置中 `--ws-port` 从 8765 改为 8100 |
| 现有录制文件 | 迁移脚本将现有 sessions 写入新 DB schema |
