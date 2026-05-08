import httpx
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from services.web_backend.aggregator import proxy_get, proxy_post, config

router = APIRouter(prefix="/api/devices", tags=["devices"])


@router.get("")
async def list_devices():
    status = await proxy_get(f"{config.collector_url}/status")
    devices = []
    if status.get("connected"):
        devices.append({
            "id":           "rk3568-1",
            "name":         "RK3568 #1",
            "type":         "rk3568",
            "connected":    True,
            "address":      status.get("client_address"),
            "capturing":    status.get("capturing"),
            "session_id":   status.get("session_id"),
            "video_frames": status.get("video_frames"),
            "audio_level_db":     status.get("audio_level_db"),
            "camera_open":        status.get("camera_open"),
            "preview_interval_s": status.get("preview_interval_s", 2.0),
        })
    return {"devices": devices}


@router.post("/{device_id}/control")
async def control(device_id: str, body: dict):
    return await proxy_post(f"{config.collector_url}/control", body)


@router.post("/preview-interval")
async def set_preview_interval(body: dict):
    return await proxy_post(f"{config.collector_url}/preview-interval", body)


@router.get("/events")
async def device_events():
    """SSE proxy: forwards collector events to the browser in real time."""
    async def forward():
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream("GET", f"{config.collector_url}/events") as resp:
                    async for chunk in resp.aiter_bytes():
                        yield chunk
        except Exception:
            pass
    return StreamingResponse(
        forward(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
