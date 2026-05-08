# services/collector/main.py
import asyncio
import glob
import os
import subprocess
import shutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket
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
        "connected":          state.connected,
        "client_address":     state.client_address,
        "session_id":         state.session_id,
        "capturing":          state.capturing,
        "camera_open":        state.camera_open,
        "video_frames":       state.total_video_frames,
        "audio_level_db":     round(state.audio_level_db, 1),
        "preview_interval_s": state.preview_interval_s,
    }


@app.post("/preview-interval")
async def set_preview_interval(body: dict):
    interval = float(body.get("interval_s", 2.0))
    interval = max(0.5, min(30.0, interval))
    state.preview_interval_s = interval
    return {"ok": True, "interval_s": interval}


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



def _session_dict(r: RecordingSession) -> dict:
    return {
        "session_id":     r.session_id,
        "device_id":      r.device_id,
        "start_time":     r.start_time,
        "end_time":       r.end_time,
        "duration_ms":    r.duration_ms,
        "video_frames":   r.video_frames,
        "resolution":     r.resolution,
        "audio_format":   r.audio_format,
        "file_mp4":       r.file_mp4,
        "file_wav":       r.file_wav,
        "process_status": r.process_status,
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("services.collector.main:app", host="0.0.0.0", port=8100, reload=True)
