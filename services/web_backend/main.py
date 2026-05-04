# services/web_backend/main.py
import dataclasses
import os
import shutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from shared.app_config import config, load_config, save_config
from services.web_backend.event_bus import start_event_bus, frontend_broadcaster
from services.web_backend.aggregator import get_dashboard
from services.web_backend.routers import devices, sessions, segments, jobs, models, media


@asynccontextmanager
async def lifespan(app: FastAPI):
    await start_event_bus()
    yield


app = FastAPI(title="web-backend", version="1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"],
                   allow_methods=["*"], allow_headers=["*"])

app.include_router(devices.router)
app.include_router(sessions.router)
app.include_router(segments.router)
app.include_router(jobs.router)
app.include_router(models.router)
app.include_router(media.router)


@app.get("/health")
def health():
    return {"ok": True, "version": "1.0", "service": "web-backend"}


@app.get("/api/dashboard")
async def dashboard():
    import httpx
    base = await get_dashboard()
    try:
        async with httpx.AsyncClient(timeout=3.0) as c:
            r = await c.get(f"{config.training_url}/gpu/status")
            base["gpu"] = r.json()
    except Exception:
        base["gpu"] = {"gpus": [], "error": "unreachable"}
    return base


@app.get("/api/config")
def get_config():
    return dataclasses.asdict(config)


@app.post("/api/config")
def update_config(body: dict):
    for k, v in body.items():
        if hasattr(config, k):
            setattr(config, k, v)
    save_config(config)
    return {"ok": True}


@app.get("/api/config/disk")
def disk_usage():
    """返回 data_dir 所在分区的磁盘使用情况。"""
    try:
        usage = shutil.disk_usage(config.data_dir)
        return {
            "data_dir":     config.data_dir,
            "total_gb":     round(usage.total / 1024**3, 1),
            "used_gb":      round(usage.used  / 1024**3, 1),
            "free_gb":      round(usage.free  / 1024**3, 1),
            "used_percent": round(usage.used / usage.total * 100, 1),
        }
    except OSError as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@app.get("/api/events")
async def sse_events():
    q = frontend_broadcaster.subscribe()
    return StreamingResponse(
        frontend_broadcaster.stream(q),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/stream.mjpeg")
async def mjpeg_proxy():
    """Proxy MJPEG live preview from collector service."""
    import httpx

    async def _stream():
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream("GET", f"{config.collector_url}/stream.mjpeg") as r:
                    async for chunk in r.aiter_bytes(4096):
                        yield chunk
        except Exception:
            return

    return StreamingResponse(
        _stream(),
        media_type="multipart/x-mixed-replace; boundary=mjpegframe",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# 生产环境：serve React 构建产物 + SPA fallback
_static = Path(__file__).parent.parent.parent / "web" / "dist"

if _static.exists():
    from fastapi.responses import FileResponse as _FileResponse

    # Serve static assets (hashed filenames, fonts, icons…)
    app.mount("/assets", StaticFiles(directory=str(_static / "assets")), name="assets")

    @app.get("/favicon.svg", include_in_schema=False)
    @app.get("/favicon.ico", include_in_schema=False)
    async def _favicon(request: Request):
        for name in ("favicon.svg", "favicon.ico"):
            f = _static / name
            if f.exists():
                return _FileResponse(str(f))
        return JSONResponse({}, status_code=404)

    # SPA catch-all: every non-API path serves index.html
    @app.get("/{full_path:path}", include_in_schema=False)
    async def _spa(full_path: str):
        return _FileResponse(str(_static / "index.html"))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("services.web_backend.main:app", host="0.0.0.0", port=8000, reload=True)
