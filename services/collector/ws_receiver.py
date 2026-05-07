# services/collector/ws_receiver.py
"""PARROT v1 WebSocket 接收端。"""

import asyncio
import json
import logging
import math
import struct
import time
from datetime import datetime, timezone
from typing import Optional

from fastapi import WebSocket, WebSocketDisconnect
from shared.protocol import decode_frame, verify_crc, FrameType, HEADER_SIZE

logger = logging.getLogger(__name__)


class CollectorState:
    def __init__(self):
        self.connected = False
        self.client_address: Optional[str] = None
        self.session_id: Optional[str] = None
        self.capturing = False
        self.total_video_frames = 0
        self.audio_level_db: float = -60.0
        self.camera_open: bool = False
        self._ws: Optional[WebSocket] = None
        self.recorder = None  # SessionRecorder instance
        self._preview_task: Optional[asyncio.Task] = None
        self._last_preview_time: float = 0.0
        self._audio_task: Optional[asyncio.Task] = None
        self._last_audio_time: float = 0.0


state = CollectorState()


async def _extract_and_push(recorder) -> None:
    """Run FFmpeg JPEG extraction in a thread so the WS event loop is never blocked."""
    from services.collector.main import push_jpeg
    jpeg = await asyncio.to_thread(recorder.extract_preview)
    if jpeg:
        push_jpeg(jpeg)


async def _extract_audio_level(recorder, broadcaster) -> None:
    """Run FFmpeg volumedetect in a thread, update state, and push SSE event."""
    level = await asyncio.to_thread(recorder.extract_audio_level)
    if level is not None:
        state.audio_level_db = level
        await broadcaster.publish("audio_level", {"level": round(level, 1)})


async def send_command(cmd: dict) -> bool:
    if state._ws is None:
        return False
    try:
        await state._ws.send_text(json.dumps(cmd, separators=(",", ":")))
        return True
    except Exception:
        return False


async def handle_ws(
    websocket: WebSocket,
    output_dir: str,
    db_factory,
    broadcaster,
    processor_url: str,
):
    import httpx
    from services.collector.recorder import SessionRecorder

    await websocket.accept()
    state.connected = True
    state.client_address = websocket.client.host if websocket.client else "unknown"
    state._ws = websocket
    recv_buf = bytearray()

    await broadcaster.publish("connected", {"address": state.client_address})
    await send_command({"cmd": "get_status"})
    logger.info("Device connected from %s", state.client_address)

    try:
        while True:
            try:
                msg = await asyncio.wait_for(websocket.receive(), timeout=90.0)
            except asyncio.TimeoutError:
                logger.warning("WebSocket receive timeout")
                break

            if msg["type"] == "websocket.disconnect":
                break

            if "text" in msg:
                await _handle_json(msg["text"], broadcaster, db_factory, processor_url)
                continue

            data = msg.get("bytes", b"")
            if not data:
                continue
            recv_buf.extend(data)

            while len(recv_buf) >= HEADER_SIZE:
                payload_len = int.from_bytes(recv_buf[12:16], "big")
                frame_total = HEADER_SIZE + payload_len
                if len(recv_buf) < frame_total:
                    break
                frame_data = bytes(recv_buf[:frame_total])
                del recv_buf[:frame_total]

                if not verify_crc(frame_data):
                    logger.debug("CRC fail, dropping frame")
                    continue
                try:
                    frame = decode_frame(frame_data)
                except ValueError:
                    continue

                if frame.frame_type == FrameType.CONTROL:
                    await _handle_control(
                        frame.payload, output_dir, db_factory,
                        broadcaster, processor_url)
                elif frame.frame_type == FrameType.MEDIA:
                    state.total_video_frames += 1
                    if state.recorder:
                        state.recorder.write_media(frame.payload)
                        now = time.monotonic()
                        # Preview at 5 fps, non-blocking
                        if (now - state._last_preview_time >= 0.2
                                and (state._preview_task is None
                                     or state._preview_task.done())):
                            state._last_preview_time = now
                            state._preview_task = asyncio.create_task(
                                _extract_and_push(state.recorder))
                        # Audio level at ~4 fps, non-blocking
                        if (now - state._last_audio_time >= 0.25
                                and (state._audio_task is None
                                     or state._audio_task.done())):
                            state._last_audio_time = now
                            state._audio_task = asyncio.create_task(
                                _extract_audio_level(state.recorder, broadcaster))

    except WebSocketDisconnect:
        pass
    finally:
        await _finalize_recording(db_factory, broadcaster, processor_url)

        # Only reset state if this WS is still the active one (guard against
        # race where a new connection is accepted before this finally block runs)
        if state._ws is websocket:
            state.connected = False
            state.capturing = False
            state._ws = None
            await broadcaster.publish("disconnected", {"address": state.client_address})
            logger.info("Device disconnected")


async def _finalize_recording(db_factory, broadcaster, processor_url: str) -> None:
    """Close recorder, remux .ts → .mp4, update DB, notify. Idempotent."""
    import httpx
    if not state.recorder:
        return
    result = state.recorder.close()
    state.recorder = None
    if state.session_id:
        _update_session_on_close(db_factory, state.session_id, result)
        await broadcaster.publish("session_end", {
            "session_id": state.session_id,
            "media_chunks": result.get("media_chunks", 0),
        })
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                await client.post(
                    f"{processor_url}/jobs/analyze",
                    json={"session_id": state.session_id})
            logger.info("Triggered processor analyze for %s", state.session_id)
        except Exception as e:
            logger.warning("Failed to trigger processor: %s", e)


def _update_session_on_close(db_factory, session_id: str, result: dict):
    from shared.db import RecordingSession
    with db_factory() as db_sess:
        sess = db_sess.get(RecordingSession, session_id)
        if sess:
            sess.end_time = datetime.now(timezone.utc).isoformat()
            sess.video_frames = result.get("media_chunks", 0)
            sess.file_mp4     = result.get("file_mp4")
            sess.file_wav     = result.get("file_wav")
            sess.process_status = "pending"
            db_sess.commit()


async def _handle_json(text: str, broadcaster, db_factory, processor_url: str):
    try:
        msg = json.loads(text)
    except json.JSONDecodeError:
        return
    cmd = msg.get("cmd")
    if cmd == "status_report":
        state.capturing = msg.get("capturing", state.capturing)
        if "camera_open" in msg:
            state.camera_open = msg["camera_open"]
    elif cmd == "capture_started":
        state.camera_open = True
        state.capturing = True
    elif cmd == "capture_stopped":
        state.capturing = False
    elif cmd == "camera_closed":
        state.camera_open = False
        state.capturing = False
        # Trigger remux immediately — don't wait for WS disconnect
        await _finalize_recording(db_factory, broadcaster, processor_url)
    await broadcaster.publish("device_status", {
        "capturing": state.capturing, "cmd": cmd})


async def _handle_control(payload: bytes, output_dir, db_factory, broadcaster, processor_url):
    from shared.db import RecordingSession
    from services.collector.recorder import SessionRecorder
    try:
        msg = json.loads(payload.decode())
    except Exception:
        return
    cmd = msg.get("cmd")

    if cmd == "start_session":
        config = msg.get("config", {})
        session_id = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        state.session_id = session_id
        state.recorder = SessionRecorder(
            output_dir, session_id,
            resolution=config.get("resolution", "1280x720"),
            audio_format=config.get("audio_format", "32kHz/16bit/stereo"))
        with db_factory() as db_sess:
            db_sess.add(RecordingSession(
                session_id=session_id,
                start_time=datetime.now(timezone.utc).isoformat(),
                resolution=config.get("resolution", "1280x720"),
                audio_format=config.get("audio_format", "32kHz/16bit/stereo"),
                process_status="pending"))
            db_sess.commit()
        await broadcaster.publish("session_start", {"session_id": session_id})
        logger.info("Recording session started: %s", session_id)

    elif cmd == "heartbeat":
        await broadcaster.publish("heartbeat", {"uptime_ms": msg.get("uptime_ms")})
