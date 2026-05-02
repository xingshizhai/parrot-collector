# services/collector/recorder.py
"""SessionRecorder v2：写 MPEG-TS，session 关闭时 remux 为 MP4。"""

import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

FFMPEG_BIN = shutil.which("ffmpeg") or "ffmpeg"


class SessionRecorder:
    def __init__(self, output_dir: str, session_id: str,
                 resolution: str = "1280x720",
                 audio_format: str = "32kHz/16bit/stereo"):
        self.session_id   = session_id
        self.resolution   = resolution
        self.audio_format = audio_format

        now = datetime.now(timezone.utc)
        date_dir = now.strftime("%Y/%m/%d")
        session_dir = Path(output_dir) / date_dir
        session_dir.mkdir(parents=True, exist_ok=True)

        base           = session_dir / f"parrot_{session_id}"
        self.ts_path   = base.with_suffix(".ts")
        self.video_path = base.with_suffix(".mp4")

        self.ts_file    = open(self.ts_path, "wb")
        self.media_chunks = 0
        self._last_ts_chunk: Optional[bytes] = None

    def write_media(self, payload: bytes):
        """将 MPEG-TS 字节块写入临时 .ts 文件。"""
        self.ts_file.write(payload)
        self.ts_file.flush()
        self._last_ts_chunk = payload
        self.media_chunks += 1

    def extract_preview(self) -> Optional[bytes]:
        """从最新 TS 块提取一帧 JPEG 用于 MJPEG 推流。"""
        if not self._last_ts_chunk:
            return None
        try:
            result = subprocess.run(
                [FFMPEG_BIN, "-y",
                 "-f", "mpegts", "-i", "pipe:0",
                 "-vframes", "1", "-f", "image2",
                 "-c:v", "mjpeg", "-q:v", "5",
                 "pipe:1"],
                input=self._last_ts_chunk,
                capture_output=True,
                timeout=3,
            )
            return result.stdout if result.returncode == 0 and result.stdout else None
        except Exception:
            return None

    def close(self) -> dict:
        """关闭 .ts 文件，remux 为 .mp4，删除临时文件。"""
        if self.ts_file and not self.ts_file.closed:
            self.ts_file.close()

        success = False
        if self.ts_path.exists() and self.media_chunks > 0:
            try:
                result = subprocess.run(
                    [FFMPEG_BIN, "-y",
                     "-i", str(self.ts_path),
                     "-c", "copy",
                     "-movflags", "+faststart",
                     str(self.video_path)],
                    capture_output=True,
                    timeout=60,
                )
                success = (result.returncode == 0)
            except Exception:
                pass

        if self.ts_path.exists():
            self.ts_path.unlink()

        return {
            "media_chunks": self.media_chunks,
            "file_mp4":     str(self.video_path) if success else None,
            "remux_ok":     success,
        }
