# services/web_backend/main.py
import dataclasses
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from services.web_backend.config import config, load_config, save_config
from services.web_backend.event_bus import start_event_bus, frontend_broadcaster
from services.web_backend.aggregator import get_dashboard
from services.web_backend.routers import devices, sessions, segments, jobs, models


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


@app.get("/api/events")
async def sse_events():
    q = frontend_broadcaster.subscribe()
    return StreamingResponse(
        frontend_broadcaster.stream(q),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# 生产环境：serve React 构建产物
_static = Path(__file__).parent.parent.parent / "web" / "dist"
if _static.exists():
    app.mount("/", StaticFiles(directory=str(_static), html=True), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("services.web_backend.main:app", host="0.0.0.0", port=8000, reload=True)
