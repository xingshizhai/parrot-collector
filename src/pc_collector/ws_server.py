"""WebSocket server for receiving PARROT v1 frames from the Pi collector."""

import asyncio
import json
import logging
import math
import struct
from datetime import datetime, timezone
from typing import Optional

import websockets
from websockets.asyncio.server import ServerConnection

from .protocol import ParrotFrame, FrameType, decode_frame, verify_crc, HEADER_SIZE

try:
    from .recorder import SessionRecorder
except ImportError:
    SessionRecorder = None  # Available when recorder.py is created

from tools.common.db import ParrotDB

logger = logging.getLogger(__name__)


class SharedState:
    """Shared state between WebSocket server and HTTP server."""

    def __init__(self):
        self.connected: bool = False
        self.client_address: Optional[str] = None
        self.last_heartbeat: Optional[datetime] = None
        self.last_frame_time: Optional[datetime] = None
        self.session_id: Optional[str] = None
        self.audio_level_db: float = -60.0  # current audio level in dBFS
        self.total_video_frames: int = 0
        self.total_audio_frames: int = 0
        self.recorder = None  # SessionRecorder (optional)
        self.db: Optional[ParrotDB] = None
        self._subscribers: list = []

        # Bidirectional control: reference to the Pi's websocket
        self._pi_websocket = None
        self.capturing: bool = False  # whether RK3568 is actively capturing
        self.device_config: dict = {}  # last known device config

    def subscribe(self, callback):
        """Register a callback for state change notifications."""
        self._subscribers.append(callback)

    async def notify(self):
        """Notify all subscribers of state change."""
        for cb in self._subscribers:
            try:
                await cb(self)
            except Exception:
                logger.exception("Subscriber callback failed")

    async def send_command(self, cmd: dict) -> bool:
        """Send a JSON control command to the RK3568 collector.

        Returns True if the command was sent, False if no device is connected.
        """
        if self._pi_websocket is None:
            logger.warning("No device connected, cannot send command: %s", cmd.get("cmd"))
            return False
        try:
            await self._pi_websocket.send(json.dumps(cmd, separators=(',', ':')))
            logger.debug("Sent command to device: %s", cmd.get("cmd"))
            return True
        except Exception as e:
            logger.error("Failed to send command to device: %s", e)
            return False


class WSServer:
    """WebSocket server that receives PARROT v1 frames from the Pi."""

    def __init__(self, host: str, port: int, output_dir: str,
                 state: SharedState, db: ParrotDB,
                 heartbeat_timeout_ms: int = 60000):
        self.host = host
        self.port = port
        self.output_dir = output_dir
        self.state = state
        self.db = db
        self.heartbeat_timeout_s = heartbeat_timeout_ms / 1000
        self._server = None
        self._recv_buffer = bytearray()

    async def start(self):
        """Start the WebSocket server."""
        self._server = await websockets.serve(
            self._handle_connection,
            self.host,
            self.port,
            max_size=10 * 1024 * 1024,  # 10MB max message (large H.264 I-frames)
        )
        logger.info("WebSocket server started on %s:%d", self.host, self.port)

    async def stop(self):
        """Stop the WebSocket server."""
        if self._server:
            self._server.close()
            await self._server.wait_closed()
            logger.info("WebSocket server stopped")

    async def _heartbeat_watchdog(self, websocket: ServerConnection):
        """Close connection if no frames received within heartbeat_timeout_s."""
        check_interval = min(10.0, self.heartbeat_timeout_s / 3)
        while True:
            await asyncio.sleep(check_interval)
            last = self.state.last_frame_time
            if last is None:
                continue
            elapsed = (datetime.now(timezone.utc) - last).total_seconds()
            if elapsed > self.heartbeat_timeout_s:
                logger.warning(
                    "Heartbeat timeout: no data for %.0fs (limit %.0fs) — closing",
                    elapsed, self.heartbeat_timeout_s,
                )
                await websocket.close()
                return

    async def _handle_connection(self, websocket: ServerConnection):
        """Handle a single Pi connection."""
        self.state.connected = True
        self.state.client_address = websocket.remote_address[0]
        self.state._pi_websocket = websocket  # store for bidirectional commands
        self._recv_buffer = bytearray()  # reset per connection
        await self.state.notify()
        logger.info("Pi connected from %s", self.state.client_address)
        # Query initial capture state from device
        await self.state.send_command({"cmd": "get_status"})

        watchdog = asyncio.create_task(self._heartbeat_watchdog(websocket))
        try:
            async for message in websocket:
                if isinstance(message, str):
                    # JSON control response from RK3568
                    await self._handle_device_response(message)
                    continue

                self.state.last_frame_time = datetime.now(timezone.utc)
                self._recv_buffer.extend(message)

                # Try to parse complete frames
                while len(self._recv_buffer) >= HEADER_SIZE:
                    # Read length field to determine frame size
                    # The length is at bytes 12-15 (big-endian uint32)
                    length_bytes = self._recv_buffer[12:16]
                    payload_len = int.from_bytes(length_bytes, byteorder='big')

                    frame_total = HEADER_SIZE + payload_len
                    if len(self._recv_buffer) < frame_total:
                        break  # Wait for more data

                    frame_data = bytes(self._recv_buffer[:frame_total])
                    del self._recv_buffer[:frame_total]

                    # Verify CRC
                    if not verify_crc(frame_data):
                        logger.warning("CRC verification failed, dropping frame")
                        continue

                    # Decode frame
                    try:
                        frame = decode_frame(frame_data)
                    except ValueError as e:
                        logger.warning("Failed to decode frame: %s", e)
                        continue

                    await self._process_frame(frame)

        except websockets.exceptions.ConnectionClosed:
            logger.info("Pi disconnected")
        finally:
            watchdog.cancel()
            # Close current recorder
            if self.state.recorder:
                self.state.recorder.close()
                self.state.recorder = None
            self.state.connected = False
            self.state.client_address = None
            self.state._pi_websocket = None
            self.state.capturing = False
            await self.state.notify()

    async def _handle_device_response(self, message: str):
        """Handle a JSON control response from the RK3568 device."""
        try:
            msg = json.loads(message)
        except json.JSONDecodeError as e:
            logger.warning("Invalid JSON from device: %s", e)
            return

        cmd = msg.get("cmd")
        if cmd == "capture_started":
            self.state.capturing = True
            logger.info("Device started capture")
        elif cmd == "capture_stopped":
            self.state.capturing = False
            logger.info("Device stopped capture")
        elif cmd == "config_ack":
            ok = msg.get("ok", False)
            errors = msg.get("errors", [])
            self.state.device_config["last_config_ack"] = {"ok": ok, "errors": errors}
            logger.info("Device config ack: ok=%s, errors=%s", ok, errors)
        elif cmd == "status_report":
            self.state.capturing = msg.get("capturing", self.state.capturing)
            self.state.device_config.update(msg)
            logger.debug("Device status report: %s", msg)
        elif cmd == "heartbeat_ack":
            logger.debug("Device heartbeat ack: uptime=%s ms", msg.get("uptime_ms"))
        else:
            logger.warning("Unknown device response: %s", cmd)

        await self.state.notify()

    async def _process_frame(self, frame: ParrotFrame):
        """Route a parsed frame to the appropriate handler."""
        if frame.frame_type == FrameType.CONTROL:
            await self._handle_control(frame)
        elif frame.frame_type == FrameType.VIDEO:
            self.state.total_video_frames += 1
            if self.state.recorder:
                self.state.recorder.write_video(frame.payload, frame.timestamp)
        elif frame.frame_type == FrameType.AUDIO:
            self.state.total_audio_frames += 1
            if self.state.recorder:
                self.state.recorder.write_audio(frame.payload, frame.timestamp)
                # Update audio level (RMS of PCM data)
                samples = struct.unpack(f'<{len(frame.payload)//2}h', frame.payload)
                if samples:
                    rms = (sum(s * s for s in samples) / len(samples)) ** 0.5
                    if rms > 0:
                        self.state.audio_level_db = 20.0 * math.log10(rms / 32768.0)
                    else:
                        self.state.audio_level_db = -100.0

    async def _handle_control(self, frame: ParrotFrame):
        """Handle a control frame."""
        try:
            msg = json.loads(frame.payload.decode('utf-8'))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            logger.warning("Invalid control frame: %s", e)
            return

        cmd = msg.get("cmd")
        if cmd == "heartbeat":
            self.state.last_heartbeat = datetime.now(timezone.utc)
            logger.debug("Heartbeat from Pi: uptime=%s ms", msg.get("uptime_ms"))

        elif cmd == "start_session":
            logger.info("Starting new recording session")
            if self.state.recorder:
                self.state.recorder.close()

            config = msg.get("config", {})
            self.state.recorder = SessionRecorder(
                output_dir=self.output_dir,
                resolution=config.get("resolution", "1920x1080"),
                audio_format=config.get("audio_format", "48kHz/16bit/stereo"),
                db=self.db,
            )
            self.state.session_id = self.state.recorder.session_id
            await self.state.notify()

        elif cmd == "stop_session":
            logger.info("Stopping recording session")
            if self.state.recorder:
                self.state.recorder.close()
                self.state.recorder = None
                self.state.session_id = None
                await self.state.notify()

        else:
            logger.warning("Unknown control command: %s", cmd)
