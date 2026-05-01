# services/collector/recorder.py
"""FFmpeg MP4/WAV 录制器（重构自 src/pc_collector/recorder.py）。"""

import os
import shutil
import subprocess
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

FFMPEG_BIN = os.environ.get("FFMPEG_BIN", "ffmpeg")


class SessionRecorder:
    def __init__(self, output_dir: str, session_id: str,
                 resolution: str = "1280x720",
                 audio_format: str = "32kHz/16bit/stereo"):
        self.session_id = session_id
        self.resolution = resolution
        self.audio_format = audio_format

        now = datetime.now(timezone.utc)
        date_dir = now.strftime("%Y/%m/%d")
        self.session_dir = Path(output_dir) / date_dir
        self.session_dir.mkdir(parents=True, exist_ok=True)

        base = self.session_dir / f"parrot_{session_id}"
        self.video_path = base.with_suffix(".mp4")
        self.audio_path = base.with_suffix(".wav")

        self.ffmpeg: Optional[subprocess.Popen] = None
        self.wav_file = None
        self.video_frames = 0
        self.audio_frames = 0
        self._last_iframe: Optional[bytes] = None

        self._start_ffmpeg()
        self._start_wav()

    def _start_ffmpeg(self):
        if not shutil.which(FFMPEG_BIN):
            raise RuntimeError(f"ffmpeg not found: {FFMPEG_BIN}")
        cmd = [FFMPEG_BIN, "-y", "-f", "h264", "-i", "pipe:0",
               "-c:v", "copy", "-movflags", "+faststart", str(self.video_path)]
        self.ffmpeg = subprocess.Popen(
            cmd, stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _start_wav(self):
        self.wav_file = wave.open(str(self.audio_path), "wb")
        self.wav_file.setnchannels(2)
        self.wav_file.setsampwidth(2)
        self.wav_file.setframerate(32000)

    @staticmethod
    def _is_iframe(data: bytes) -> bool:
        """Return True if data contains an H.264 IDR NAL unit (type 5)."""
        i = 0
        while i < len(data) - 4:
            if data[i:i+4] == b'\x00\x00\x00\x01':
                nal_type = data[i+4] & 0x1F if i + 4 < len(data) else 0
                if nal_type == 5:
                    return True
                i += 4
            else:
                i += 1
        return False

    def write_video(self, payload: bytes):
        if self._is_iframe(payload):
            self._last_iframe = payload
        if self.ffmpeg and self.ffmpeg.stdin and self.ffmpeg.poll() is None:
            try:
                self.ffmpeg.stdin.write(payload)
                self.ffmpeg.stdin.flush()
                self.video_frames += 1
            except BrokenPipeError:
                pass

    def write_audio(self, payload: bytes):
        if self.wav_file:
            self.wav_file.writeframes(payload)
            self.audio_frames += 1

    def extract_preview(self) -> Optional[bytes]:
        """Decode latest buffered IDR frame to JPEG for web preview."""
        if not self._last_iframe:
            return None
        try:
            result = subprocess.run(
                [FFMPEG_BIN, "-y", "-f", "h264", "-i", "pipe:0",
                 "-vframes", "1", "-f", "image2", "-c:v", "mjpeg", "-q:v", "5", "pipe:1"],
                input=self._last_iframe, capture_output=True, timeout=5)
            return result.stdout if result.returncode == 0 and result.stdout else None
        except Exception:
            return None

    def close(self) -> dict:
        """Close recorder and return result metadata."""
        if self.wav_file:
            self.wav_file.close()
            self.wav_file = None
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
            self.ffmpeg = None
        return {
            "video_frames": self.video_frames,
            "audio_frames": self.audio_frames,
            "file_mp4": str(self.video_path),
            "file_wav": str(self.audio_path),
        }
