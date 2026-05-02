from fastapi import APIRouter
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
            "audio_level_db": status.get("audio_level_db"),
            "camera_open":  status.get("camera_open"),
            "audio_frames": status.get("audio_frames"),
        })
    return {"devices": devices}


@router.post("/{device_id}/control")
async def control(device_id: str, body: dict):
    return await proxy_post(f"{config.collector_url}/control", body)
