# services/collector/main.py
import asyncio
import glob
import os
import subprocess
import shutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from shared.db import get_session_factory, RecordingSession
from services.collector.events import broadcaster
from services.collector.ws_receiver import state, handle_ws, send_command

from shared.app_config import config as _cfg

os.makedirs(_cfg.data_dir, exist_ok=True)
db_factory    = get_session_factory(_cfg.db_path)
OUTPUT_DIR    = _cfg.data_dir
PROCESSOR_URL = _cfg.processor_url


def _remux_orphaned_ts(output_dir: str) -> None:
    """启动时将上次异常退出遗留的 .ts 文件 remux 为 .mp4。"""
    ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"
    for ts in Path(output_dir).rglob("*.ts"):
        mp4 = ts.with_suffix(".mp4")
        if mp4.exists():
            ts.unlink()  # mp4 already there — discard ts
            continue
        try:
            r = subprocess.run(
                [ffmpeg_bin, "-y", "-i", str(ts),
                 "-c", "copy", "-movflags", "+faststart", str(mp4)],
                capture_output=True, timeout=120,
            )
            if r.returncode == 0:
                ts.unlink()
            # on failure: leave ts intact so user can recover manually
        except Exception:
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Run remux in background so the app starts accepting connections immediately
    asyncio.create_task(asyncio.to_thread(_remux_orphaned_ts, OUTPUT_DIR))
    yield


app = FastAPI(title="collector-service", version="1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"],
                   allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
def health():
    return {"ok": True, "version": "1.0", "service": "collector"}


@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket):
    await handle_ws(websocket, OUTPUT_DIR, db_factory, broadcaster, PROCESSOR_URL)


@app.websocket("/")
async def ws_endpoint_root(websocket: WebSocket):
    """Root path alias for rk_collector compatibility (connects to ws://host:port/)."""
    await handle_ws(websocket, OUTPUT_DIR, db_factory, broadcaster, PROCESSOR_URL)


@app.get("/status")
def get_status():
    return {
        "connected":      state.connected,
        "client_address": state.client_address,
        "session_id":     state.session_id,
        "capturing":      state.capturing,
        "camera_open":    state.camera_open,
        "video_frames":   state.total_video_frames,
        "audio_frames":   state.total_audio_frames,
        "audio_level_db": round(state.audio_level_db, 1),
    }


@app.post("/control")
async def control(body: dict):
    cmd = body.get("cmd")
    if not cmd:
        return JSONResponse({"error": "Missing cmd"}, status_code=400)
    ok = await send_command(body)
    if not ok:
        return JSONResponse({"error": "Device not connected"}, status_code=503)
    return {"ok": True, "cmd": cmd}


@app.get("/sessions")
def list_sessions(page: int = 1, limit: int = 20):
    offset = (page - 1) * limit
    with db_factory() as s:
        rows = (s.query(RecordingSession)
                 .order_by(RecordingSession.start_time.desc())
                 .offset(offset).limit(limit).all())
        return {"sessions": [_session_dict(r) for r in rows]}


@app.get("/sessions/{session_id}")
def get_session(session_id: str):
    with db_factory() as s:
        row = s.get(RecordingSession, session_id)
    if not row:
        return JSONResponse({"error": "Not found"}, status_code=404)
    return _session_dict(row)


@app.get("/sessions/{session_id}/preview.jpg")
def preview(session_id: str):
    if not state.recorder or state.session_id != session_id:
        return JSONResponse({"error": "No active preview"}, status_code=404)
    data = state.recorder.extract_preview()
    if not data:
        return JSONResponse({"error": "No preview available"}, status_code=404)
    return Response(content=data, media_type="image/jpeg")


@app.delete("/sessions/{session_id}")
def delete_session(session_id: str):
    with db_factory() as s:
        row = s.get(RecordingSession, session_id)
        if not row:
            return JSONResponse({"error": "Not found"}, status_code=404)
        for f in [row.file_mp4, row.file_wav]:
            if f and os.path.exists(f):
                os.remove(f)
        s.delete(row)
        s.commit()
    return {"ok": True}


@app.get("/events")
async def sse_events():
    q = broadcaster.subscribe()
    return StreamingResponse(
        broadcaster.stream(q),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ── MJPEG 推流 ─────────────────────────────────────────────
# 轮询方案：每位订阅者自己 sleep 轮询 _latest_frame_id，完全避免队列溢出问题。
_latest_jpeg: bytes | None = None
_latest_frame_id: int = 0


def push_jpeg(jpeg: bytes) -> None:
    """更新最新预览帧。订阅者通过轮询 _latest_frame_id 检测到新帧。"""
    global _latest_jpeg, _latest_frame_id
    _latest_jpeg = jpeg
    _latest_frame_id += 1


@app.get("/stream.mjpeg")
async def mjpeg_stream():
    """multipart/x-mixed-replace MJPEG 流，浏览器用 <img src=...> 直接播放。"""
    async def generate():
        last_id = -1
        while True:
            fid = _latest_frame_id
            if fid != last_id and _latest_jpeg is not None:
                last_id = fid
                jpeg = _latest_jpeg  # capture before yielding to avoid race
                part = (
                    b"--mjpegframe\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    b"Content-Length: " + str(len(jpeg)).encode() + b"\r\n\r\n"
                    + jpeg + b"\r\n"
                )
                yield part
            else:
                await asyncio.sleep(0.2)

    return StreamingResponse(
        generate(),
        media_type="multipart/x-mixed-replace; boundary=mjpegframe",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _session_dict(r: RecordingSession) -> dict:
    return {
        "session_id":     r.session_id,
        "device_id":      r.device_id,
        "start_time":     r.start_time,
        "end_time":       r.end_time,
        "duration_ms":    r.duration_ms,
        "video_frames":   r.video_frames,
        "audio_frames":   r.audio_frames,
        "resolution":     r.resolution,
        "audio_format":   r.audio_format,
        "file_mp4":       r.file_mp4,
        "file_wav":       r.file_wav,
        "process_status": r.process_status,
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("services.collector.main:app", host="0.0.0.0", port=8100, reload=True)
