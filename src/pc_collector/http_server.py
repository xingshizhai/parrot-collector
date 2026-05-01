"""HTTP server + Web UI for the PC collector monitoring dashboard."""

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from aiohttp import web

from .config import CollectorConfig
from .ws_server import SharedState

try:
    from tools.common.db import ParrotDB
except ImportError:
    ParrotDB = None

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# SSE helper
# ---------------------------------------------------------------------------

class SSEConnection:
    """Represents a single browser SSE connection."""

    def __init__(self, response: web.StreamResponse):
        self.response = response
        self.queue: asyncio.Queue = asyncio.Queue()
        self.closed = False

    async def put(self, event: str, data: dict):
        """Enqueue an SSE event."""
        payload = f"event: {event}\ndata: {json.dumps(data)}\n\n"
        await self.queue.put(payload)

    async def drain(self):
        """Write queued events to the HTTP stream until closed."""
        while not self.closed:
            try:
                payload = await asyncio.wait_for(self.queue.get(), timeout=1.0)
                await self.response.write(payload.encode("utf-8"))
            except asyncio.TimeoutError:
                continue
            except (ConnectionResetError, ConnectionError):
                break


# ---------------------------------------------------------------------------
# Control endpoints (PC → RK3568)
# ---------------------------------------------------------------------------

async def handle_control(request: web.Request) -> web.Response:
    """POST /api/control — send control command to RK3568 device.

    Body: JSON with "cmd" field.
    Supported commands: start_capture, stop_capture, get_status, heartbeat_req
    """
    state: SharedState = request.app["shared_state"]

    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "Invalid JSON"}, status=400)

    cmd = body.get("cmd")
    if not cmd:
        return web.json_response({"error": "Missing 'cmd' field"}, status=400)

    # Commands that only go to device
    if cmd in ("start_capture", "stop_capture", "get_status", "heartbeat_req"):
        ok = await state.send_command(body)
        if not ok:
            return web.json_response({"error": "Device not connected"}, status=503)
        return web.json_response({"ok": True, "cmd": cmd})

    return web.json_response({"error": f"Unknown command: {cmd}"}, status=400)


async def handle_config(request: web.Request) -> web.Response:
    """POST /api/config — send configuration update to RK3568 device.

    Body: JSON with optional fields:
      width, height, fps, bitrate, codec ("h264"/"h265"), fmt ("nv12"/"yuyv")
    """
    state: SharedState = request.app["shared_state"]

    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "Invalid JSON"}, status=400)

    # Build the set_config command
    cmd = {"cmd": "set_config"}
    if "width" in body:
        cmd["width"] = int(body["width"])
    if "height" in body:
        cmd["height"] = int(body["height"])
    if "fps" in body:
        cmd["fps"] = int(body["fps"])
    if "bitrate" in body:
        cmd["bitrate"] = int(body["bitrate"])
    if "codec" in body:
        cmd["codec"] = body["codec"]
    if "fmt" in body:
        cmd["fmt"] = body["fmt"]

    ok = await state.send_command(cmd)
    if not ok:
        return web.json_response({"error": "Device not connected"}, status=503)

    state.device_config.update({k: v for k, v in cmd.items() if k != "cmd"})
    return web.json_response({"ok": True, "config": cmd})


# ---------------------------------------------------------------------------
# Route handlers
# ---------------------------------------------------------------------------

async def handle_index(request: web.Request) -> web.Response:
    """Serve the main dashboard page."""
    web_ui = Path(__file__).parent / "web_ui"
    index = web_ui / "index.html"
    if index.exists():
        return web.FileResponse(index)
    return web.Response(text="Dashboard not found", status=404)


async def handle_static(request: web.Request) -> web.Response:
    """Serve static files from web_ui/."""
    filename = request.match_info.get("filename", "")
    web_ui = Path(__file__).parent / "web_ui"
    filepath = (web_ui / filename).resolve()

    # Prevent directory traversal
    if not str(filepath).startswith(str(web_ui.resolve())):
        return web.Response(text="Forbidden", status=403)
    if not filepath.exists():
        return web.Response(text="Not found", status=404)

    return web.FileResponse(filepath)


async def handle_status(request: web.Request) -> web.Response:
    """GET /api/status — current connection & recording status."""
    state: SharedState = request.app["shared_state"]
    uptime = time.time() - request.app["start_time"]

    payload = {
        "connected": state.connected,
        "client_address": state.client_address,
        "session_id": state.session_id,
        "audio_level_dbfs": round(state.audio_level_db, 1),
        "frame_count_video": state.total_video_frames,
        "frame_count_audio": state.total_audio_frames,
        "uptime_s": round(uptime, 1),
        "last_heartbeat": state.last_heartbeat.isoformat() if state.last_heartbeat else None,
        "capturing": state.capturing,
        "device_config": state.device_config,
    }
    return web.json_response(payload)


async def handle_sessions(request: web.Request) -> web.Response:
    """GET /api/sessions — recent recording sessions from ParrotDB."""
    state: SharedState = request.app["shared_state"]
    db: Optional[ParrotDB] = state.db
    limit = int(request.query.get("limit", 50))

    if db is None:
        return web.json_response({"sessions": [], "error": "Database not available"})

    sessions = db.list_sessions(limit=limit)
    return web.json_response({
        "sessions": [
            {
                "session_id": s.session_id,
                "start_time": s.start_time,
                "end_time": s.end_time,
                "duration_ms": s.duration_ms,
                "video_frames": s.video_frames,
                "audio_frames": s.audio_frames,
                "resolution": s.resolution,
                "audio_format": s.audio_format,
            }
            for s in sessions
        ]
    })


async def handle_preview(request: web.Request) -> web.Response:
    """GET /api/preview.jpg — latest video frame as JPEG."""
    state: SharedState = request.app["shared_state"]
    cache = request.app.get("preview_cache")

    # Return cached frame if still fresh (< 2s)
    if cache:
        jpeg_bytes, cached_at = cache
        if time.time() - cached_at < 2.0:
            return web.Response(body=jpeg_bytes, content_type="image/jpeg")

    recorder = state.recorder
    if recorder is None:
        return web.Response(text="No active recording session", status=404)

    jpeg_bytes = recorder.extract_video_frame()
    if jpeg_bytes is None:
        return web.Response(text="No preview available", status=404)

    request.app["preview_cache"] = (jpeg_bytes, time.time())
    return web.Response(body=jpeg_bytes, content_type="image/jpeg")


async def handle_events(request: web.Request) -> web.StreamResponse:
    """GET /events — SSE endpoint for real-time updates."""
    state: SharedState = request.app["shared_state"]

    response = web.StreamResponse(
        status=200,
        reason="OK",
        headers={
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
    await response.prepare(request)

    conn = SSEConnection(response)
    request.app["sse_connections"].append(conn)

    # Send initial state
    await conn.put("state", {
        "connected": state.connected,
        "capturing": state.capturing,
        "audio_level": round(state.audio_level_db, 1),
        "session_id": state.session_id,
    })

    try:
        await conn.drain()
    finally:
        conn.closed = True
        request.app["sse_connections"].remove(conn)
        logger.debug("SSE client disconnected")

    return response


# ---------------------------------------------------------------------------
# Background audio-level pusher
# ---------------------------------------------------------------------------

async def _audio_level_pusher(app: web.Application):
    """Periodically push audio level + status to all SSE subscribers."""
    interval = app["push_interval"]
    while True:
        await asyncio.sleep(interval)
        state: SharedState = app["shared_state"]
        connections: list[SSEConnection] = app["sse_connections"]

        event_data = {
            "connected": state.connected,
            "capturing": state.capturing,
            "audio_level": round(state.audio_level_db, 1),
            "session_id": state.session_id,
            "frame_count_video": state.total_video_frames,
            "frame_count_audio": state.total_audio_frames,
        }
        for conn in connections:
            try:
                await conn.put("state", event_data)
            except Exception:
                logger.debug("Failed to push SSE event to subscriber")


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------

def create_http_app(
    shared_state: SharedState,
    db: Optional["ParrotDB"] = None,
    config: Optional[CollectorConfig] = None,
) -> web.Application:
    """Create and configure the aiohttp web application.

    Args:
        shared_state: SharedState instance from ws_server.
        db: ParrotDB instance (optional).
        config: CollectorConfig (optional, used for push interval).

    Returns:
        Configured aiohttp.web.Application.
    """
    app = web.Application()
    app["shared_state"] = shared_state
    app["db"] = db
    app["start_time"] = time.time()
    app["sse_connections"] = []
    app["preview_cache"] = None  # (bytes, timestamp)
    app["push_interval"] = config.video_preview_interval_s if config else 0.5

    # REST API
    app.router.add_get("/api/status", handle_status)
    app.router.add_get("/api/sessions", handle_sessions)
    app.router.add_get("/api/preview.jpg", handle_preview)
    app.router.add_post("/api/control", handle_control)
    app.router.add_post("/api/config", handle_config)

    # SSE
    app.router.add_get("/events", handle_events)

    # Web UI
    app.router.add_get("/", handle_index)
    app.router.add_get("/static/{filename}", handle_static)

    # Start background audio-level pusher
    async def on_startup(app):
        app["pusher_task"] = asyncio.create_task(_audio_level_pusher(app))

    async def on_shutdown(app):
        if "pusher_task" in app:
            app["pusher_task"].cancel()
            try:
                await app["pusher_task"]
            except asyncio.CancelledError:
                pass

    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)

    return app


def run_http(
    shared_state: SharedState,
    db: Optional["ParrotDB"] = None,
    config: Optional[CollectorConfig] = None,
    host: str = "0.0.0.0",
    port: int = 8766,
):
    """Blocking helper to start the HTTP server (for standalone use)."""
    if config is None:
        config = CollectorConfig()
    app = create_http_app(shared_state, db, config)
    web.run_app(app, host=host, port=port)
