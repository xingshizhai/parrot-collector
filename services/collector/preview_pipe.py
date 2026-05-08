# services/collector/preview_pipe.py
"""Persistent FFmpeg preview pipe: MPEG-TS stdin → JPEG stdout at ~2 fps."""

import asyncio
import base64
import logging
import shutil
import subprocess
import threading

logger = logging.getLogger(__name__)

FFMPEG_BIN = shutil.which("ffmpeg") or "ffmpeg"


class PreviewPipe:
    """Persistent FFmpeg subprocess: feeds MPEG-TS, emits preview_frame SSE events.

    Keeps FFmpeg alive for the duration of a recording session so each frame
    incurs no subprocess startup cost. A background thread reads JPEG output
    by scanning for SOI/EOI byte markers and dispatches preview_frame events
    via the asyncio broadcaster.
    """

    def __init__(self, broadcaster, loop: asyncio.AbstractEventLoop):
        self._broadcaster = broadcaster
        self._loop = loop
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._stopped = False

    def start(self) -> None:
        self._stopped = False
        self._proc = subprocess.Popen(
            [FFMPEG_BIN, "-hide_banner", "-loglevel", "error",
             "-f", "mpegts", "-i", "pipe:0",
             "-an",
             "-vf", "fps=2,scale=640:-2",
             "-f", "image2pipe",
             "-c:v", "mjpeg", "-q:v", "5",
             "pipe:1"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self._thread = threading.Thread(target=self._read_frames, daemon=True)
        self._thread.start()
        logger.info("PreviewPipe started (pid=%d)", self._proc.pid)

    def feed(self, data: bytes) -> None:
        if self._stopped or not self._proc or not self._proc.stdin:
            return
        try:
            self._proc.stdin.write(data)
            self._proc.stdin.flush()
        except (BrokenPipeError, OSError):
            pass

    def stop(self) -> None:
        self._stopped = True
        if self._proc:
            try:
                self._proc.stdin.close()
            except Exception:
                pass
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait()
            self._proc = None
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None
        logger.info("PreviewPipe stopped")

    def _read_frames(self) -> None:
        """Background thread: parse JPEG frames, dispatch SSE events."""
        SOI = b"\xff\xd8"
        EOI = b"\xff\xd9"
        buf = b""
        while not self._stopped and self._proc and self._proc.stdout:
            try:
                chunk = self._proc.stdout.read(4096)
                if not chunk:
                    break
                buf += chunk
                while True:
                    start = buf.find(SOI)
                    if start == -1:
                        buf = b""
                        break
                    end = buf.find(EOI, start + 2)
                    if end == -1:
                        buf = buf[start:]
                        break
                    jpeg_bytes = buf[start : end + 2]
                    buf = buf[end + 2:]
                    b64 = base64.b64encode(jpeg_bytes).decode()
                    coro = self._broadcaster.publish("preview_frame", {"data": b64})
                    asyncio.run_coroutine_threadsafe(coro, self._loop)
            except Exception as exc:
                if not self._stopped:
                    logger.debug("PreviewPipe reader error: %s", exc)
                break
