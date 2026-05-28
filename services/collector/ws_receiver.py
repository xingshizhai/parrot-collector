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
from shared.app_config import config as _cfg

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
        self.preview_interval_s: float = _cfg.preview_interval_s
        # Last merged start_session config; used when RK only sends capture_started
        # after stop/start on the same WebSocket (no second start_session).
        self.last_session_config: dict = {}


state = CollectorState()


async def _extract_and_push(recorder, broadcaster) -> None:
    """Extract one JPEG in a thread, publish preview_frame SSE event."""
    import base64
    jpeg = await asyncio.to_thread(recorder.extract_preview)
    if jpeg:
        b64 = base64.b64encode(jpeg).decode()
        await broadcaster.publish("preview_frame", {"data": b64})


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
                await _handle_json(
                    msg["text"], output_dir, broadcaster, db_factory, processor_url)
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
                        # Preview throttled by configurable interval, non-blocking
                        if (now - state._last_preview_time >= state.preview_interval_s
                                and (state._preview_task is None
                                     or state._preview_task.done())):
                            state._last_preview_time = now
                            state._preview_task = asyncio.create_task(
                                _extract_and_push(state.recorder, broadcaster))
                        # Audio level at ~10 fps, non-blocking
                        if (now - state._last_audio_time >= 0.1
                                and (state._audio_task is None
                                     or state._audio_task.done())):
                            state._last_audio_time = now
                            state._audio_task = asyncio.create_task(
                                _extract_audio_level(state.recorder, broadcaster))

    except WebSocketDisconnect:
        pass
    finally:
        # Snapshot and clear recorder/session_id BEFORE any await to prevent a
        # concurrent new connection's start_session from stealing our state
        # mid-finalize (which would close the new session's recorder prematurely
        # and leave this session's file un-remuxed).
        _recorder   = state.recorder
        _session_id = state.session_id
        state.recorder = None
        await _finalize_recording(db_factory, broadcaster, processor_url,
                                   _recorder, _session_id)

        # Only reset state if this WS is still the active one (guard against
        # race where a new connection is accepted before this finally block runs)
        if state._ws is websocket:
            state.connected = False
            state.capturing = False
            state._ws = None
            await broadcaster.publish("disconnected", {"address": state.client_address})
            logger.info("Device disconnected")


async def _finalize_recording(db_factory, broadcaster, processor_url: str,
                               _recorder=None, _session_id=None) -> None:
    """Close recorder, remux .ts → .mp4, update DB, notify. Idempotent.

    Pass _recorder/_session_id explicitly from handle_ws finally to avoid the
    race condition where a new connection's start_session overwrites global
    state.recorder/state.session_id before this function completes.
    """
    import httpx
    # Use explicit args when provided (race-safe); fall back to global state
    # for legacy callers (camera_closed JSON path).
    recorder   = _recorder   if _recorder   is not None else state.recorder
    session_id = _session_id if _session_id is not None else state.session_id
    if recorder is None:
        return
    # Clear global state only if we took from it (avoid clearing a new session).
    if _recorder is None:
        state.recorder = None

    result = await asyncio.to_thread(recorder.close)
    if session_id:
        _update_session_on_close(db_factory, session_id, result)
        await broadcaster.publish("session_end", {
            "session_id": session_id,
            "media_chunks": result.get("media_chunks", 0),
        })
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                await client.post(
                    f"{processor_url}/jobs/analyze",
                    json={"session_id": session_id})
            logger.info("Triggered processor analyze for %s", session_id)
        except Exception as e:
            logger.warning("Failed to trigger processor: %s", e)


def _update_session_on_close(db_factory, session_id: str, result: dict):
    from shared.db import RecordingSession
    try:
        with db_factory() as db_sess:
            sess = db_sess.get(RecordingSession, session_id)
            if sess:
                sess.end_time       = datetime.now(timezone.utc).isoformat()
                sess.video_frames   = result.get("media_chunks", 0)
                sess.file_mp4       = result.get("file_mp4")
                sess.file_wav       = result.get("file_wav")
                sess.process_status = "pending"
                if result.get("resolution"):
                    sess.resolution = result["resolution"]
                db_sess.commit()
                logger.info("Session %s closed: %d chunks, mp4=%s, res=%s",
                            session_id, result.get("media_chunks", 0),
                            result.get("file_mp4"), result.get("resolution"))
            else:
                logger.warning("Session %s not found in DB on close", session_id)
    except Exception as e:
        logger.error("Failed to update session %s on close: %s", session_id, e)


async def _open_recording_session(
    output_dir: str, db_factory, broadcaster, config: dict,
) -> None:
    """Create SessionRecorder + DB row. Caller must ensure state.recorder is None."""
    from shared.db import RecordingSession
    from services.collector.recorder import SessionRecorder

    if state.recorder is not None:
        logger.warning("_open_recording_session skipped: recorder already active")
        return
    session_id = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    state.session_id = session_id
    res = config.get("resolution", "1280x720")
    af = config.get("audio_format", "32kHz/16bit/stereo")
    state.recorder = SessionRecorder(
        output_dir, session_id, resolution=res, audio_format=af)
    with db_factory() as db_sess:
        db_sess.add(RecordingSession(
            session_id=session_id,
            start_time=datetime.now(timezone.utc).isoformat(),
            resolution=res,
            audio_format=af,
            process_status="pending"))
        db_sess.commit()
    await broadcaster.publish("session_start", {"session_id": session_id})
    logger.info("Recording session started: %s", session_id)


async def _handle_json(
    text: str,
    output_dir: str,
    broadcaster,
    db_factory,
    processor_url: str,
):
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
        # RK sends start_session only once per TCP connection. After camera_closed
        # the recorder is cleared; the next start_capture only yields this JSON
        # ack — open a new session here so MEDIA frames are written again.
        if state.recorder is None:
            defaults = {
                "resolution":   "1280x720",
                "audio_format": "32kHz/16bit/stereo",
            }
            cfg = {**defaults, **state.last_session_config}
            await _open_recording_session(
                output_dir, db_factory, broadcaster, cfg)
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
    try:
        msg = json.loads(payload.decode())
    except Exception:
        return
    cmd = msg.get("cmd")

    if cmd == "start_session":
        # If a recorder is already open (e.g. device reconnected without sending
        # camera_closed), finalize the stale session before starting the new one.
        if state.recorder:
            logger.warning("start_session while recorder active — finalizing stale session %s",
                           state.session_id)
            stale_recorder   = state.recorder
            stale_session_id = state.session_id
            state.recorder   = None
            await _finalize_recording(db_factory, broadcaster, processor_url,
                                       stale_recorder, stale_session_id)

        defaults = {
            "resolution":   "1280x720",
            "audio_format": "32kHz/16bit/stereo",
        }
        incoming = msg.get("config") or {}
        merged = {**defaults, **state.last_session_config, **incoming}
        state.last_session_config = merged
        await _open_recording_session(
            output_dir, db_factory, broadcaster, merged)

    elif cmd == "heartbeat":
        await broadcaster.publish("heartbeat", {"uptime_ms": msg.get("uptime_ms")})
