"""Session recorder: writes H.264 to FFmpeg and PCM to WAV files."""

import json
import os
import shutil
import subprocess
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from tools.common.db import ParrotDB

# Detect FFmpeg binary path (supports FFMPEG_BIN env var override)
FFMPEG_BIN = os.environ.get("FFMPEG_BIN", "ffmpeg")
if not shutil.which(FFMPEG_BIN):
    # Fallback: try common Windows paths
    for candidate in [r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\Program Files\ffmpeg\ffmpeg.exe"]:
        if shutil.which(candidate):
            FFMPEG_BIN = candidate
            break


class SessionRecorder:
    """Records a single session to MP4 + WAV files."""

    def __init__(self, output_dir: str, resolution: str = "1920x1080",
                 audio_format: str = "48kHz/16bit/stereo",
                 db: Optional[ParrotDB] = None):
        self.output_dir = Path(output_dir)
        self.resolution = resolution
        self.audio_format = audio_format
        self.db = db

        # Session ID from timestamp
        now = datetime.now(timezone.utc)
        self.session_id = now.strftime("%Y%m%d_%H%M%S")

        # Create date-based directory structure
        date_dir = now.strftime("%Y/%m/%d")
        self.session_dir = self.output_dir / date_dir
        self.session_dir.mkdir(parents=True, exist_ok=True)

        # File paths
        base = self.session_dir / f"parrot_{self.session_id}"
        self.video_path = base.with_suffix(".mp4")
        self.audio_path = base.with_suffix(".wav")
        self.meta_path = base.with_suffix(".json")

        # FFmpeg subprocess for video
        self.ffmpeg: Optional[subprocess.Popen] = None
        self._start_ffmpeg()

        # WAV file for audio
        self.wav_file = wave.open(str(self.audio_path), 'wb')
        self.wav_file.setnchannels(2)   # stereo
        self.wav_file.setsampwidth(2)   # 16-bit
        self.wav_file.setframerate(32000)

        # Statistics
        self.start_time = now
        self.end_time: Optional[datetime] = None
        self.video_frames = 0
        self.audio_frames = 0
        self.video_dropped = 0
        self.audio_dropped = 0
        self.start_timestamp_ms: Optional[int] = None

        # Latest decodable H.264 IDR frame (SPS+PPS+IDR) kept for live preview
        self._last_iframe: Optional[bytes] = None

        # Register session in DB
        if self.db:
            self.db.create_session(
                session_id=self.session_id,
                start_time=now.isoformat(),
                resolution=resolution,
                audio_format=audio_format,
            )

    def _start_ffmpeg(self):
        """Start FFmpeg subprocess for H.264 → MP4 muxing."""
        if not shutil.which(FFMPEG_BIN):
            raise RuntimeError(
                f"FFmpeg not found at '{FFMPEG_BIN}'. "
                "Install FFmpeg or set FFMPEG_BIN environment variable."
            )
        cmd = [
            FFMPEG_BIN, "-y",
            "-f", "h264",
            "-i", "pipe:0",
            "-c:v", "copy",
            "-movflags", "+faststart",
            str(self.video_path),
        ]
        self.ffmpeg = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    @staticmethod
    def _is_iframe(data: bytes) -> bool:
        """Return True if the H.264 Annex-B data contains an IDR slice (type 5)."""
        i = 0
        while i < len(data) - 4:
            if data[i:i+4] == b'\x00\x00\x00\x01':
                nal_type = data[i+4] & 0x1F if i + 4 < len(data) else 0
                if nal_type == 5:
                    return True
                i += 4
            elif data[i:i+3] == b'\x00\x00\x01':
                nal_type = data[i+3] & 0x1F if i + 3 < len(data) else 0
                if nal_type == 5:
                    return True
                i += 3
            else:
                i += 1
        return False

    def write_video(self, payload: bytes, timestamp_ms: int):
        """Write an H.264 NALU to FFmpeg stdin."""
        if self._is_iframe(payload):
            self._last_iframe = payload
        if self.ffmpeg and self.ffmpeg.stdin and self.ffmpeg.poll() is None:
            try:
                self.ffmpeg.stdin.write(payload)
                self.ffmpeg.stdin.flush()
                self.video_frames += 1
            except BrokenPipeError:
                self.video_dropped += 1

    def write_audio(self, payload: bytes, timestamp_ms: int):
        """Write PCM audio frames to WAV file."""
        try:
            self.wav_file.writeframes(payload)
            self.audio_frames += 1
        except Exception:
            self.audio_dropped += 1

    def extract_video_frame(self) -> Optional[bytes]:
        """Decode the latest buffered IDR frame to JPEG for web preview."""
        if not self._last_iframe:
            return None

        try:
            result = subprocess.run(
                [
                    FFMPEG_BIN, "-y",
                    "-f", "h264",
                    "-i", "pipe:0",
                    "-vframes", "1",
                    "-f", "image2",
                    "-c:v", "mjpeg",
                    "-q:v", "5",
                    "pipe:1",
                ],
                input=self._last_iframe,
                capture_output=True,
                timeout=5,
            )
            if result.returncode == 0 and result.stdout:
                return result.stdout
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass
        return None

    def close(self):
        """Close the session: stop FFmpeg, close WAV, write metadata."""
        self.end_time = datetime.now(timezone.utc)

        # Close WAV file
        if hasattr(self, 'wav_file') and self.wav_file:
            try:
                self.wav_file.close()
            except Exception:
                pass

        # Stop FFmpeg
        if self.ffmpeg:
            if self.ffmpeg.stdin:
                try:
                    self.ffmpeg.stdin.close()
                except Exception:
                    pass
            try:
                self.ffmpeg.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.ffmpeg.kill()

        # Write metadata JSON
        duration_ms = int((self.end_time - self.start_time).total_seconds() * 1000)
        metadata = {
            "session_id": self.session_id,
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat(),
            "duration_ms": duration_ms,
            "video_frames": self.video_frames,
            "audio_frames": self.audio_frames,
            "video_dropped_frames": self.video_dropped,
            "audio_dropped_frames": self.audio_dropped,
            "resolution": self.resolution,
            "audio_format": self.audio_format,
        }
        with open(self.meta_path, 'w') as f:
            json.dump(metadata, f, indent=2)

        # Update DB
        if self.db:
            self.db.update_session(
                self.session_id,
                end_time=self.end_time.isoformat(),
                duration_ms=duration_ms,
                video_frames=self.video_frames,
                audio_frames=self.audio_frames,
                video_dropped_frames=self.video_dropped,
                audio_dropped_frames=self.audio_dropped,
            )

    @property
    def duration_ms(self) -> int:
        """Current session duration in milliseconds."""
        end = self.end_time or datetime.now(timezone.utc)
        return int((end - self.start_time).total_seconds() * 1000)
