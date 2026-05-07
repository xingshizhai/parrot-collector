# services/collector/recorder.py
"""SessionRecorder v2：写 MPEG-TS，session 关闭时 remux 为 MP4。"""

import collections
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

FFMPEG_BIN = shutil.which("ffmpeg") or "ffmpeg"

# Keep ~1 MB of recent TS data (256 × 4096 B) — enough for at least one I-frame
_PREVIEW_BUF_CHUNKS = 256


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
        self._preview_buf: collections.deque = collections.deque(maxlen=_PREVIEW_BUF_CHUNKS)

    def write_media(self, payload: bytes):
        """将 MPEG-TS 字节块写入临时 .ts 文件。"""
        self.ts_file.write(payload)
        self.ts_file.flush()
        self._preview_buf.append(payload)
        self.media_chunks += 1

    def extract_preview(self) -> Optional[bytes]:
        """从最近 TS 数据提取一帧 JPEG 用于 MJPEG 推流。

        GOP = fps*2 ≈ 60-120 chunks，需要保留至少一个完整 GOP 的数据才能
        保证 FFmpeg 能找到 I 帧。使用全部 256 块（~1 MB，约 2-4 个 GOP）。
        """
        if not self._preview_buf:
            return None
        ts_data = b"".join(self._preview_buf)
        try:
            result = subprocess.run(
                [FFMPEG_BIN, "-y",
                 "-f", "mpegts", "-i", "pipe:0",
                 "-vframes", "1", "-f", "image2",
                 "-c:v", "mjpeg", "-q:v", "5",
                 "pipe:1"],
                input=ts_data,
                capture_output=True,
                timeout=3,
            )
            return result.stdout if result.returncode == 0 and result.stdout else None
        except Exception:
            return None

    def extract_audio_level(self, recent_chunks: int = 60) -> Optional[float]:
        """Compute mean audio level (dBFS) from recent TS data via volumedetect.

        Uses only the last `recent_chunks` chunks (~1 s at 2 Mbps) so the
        reading reflects current level rather than a long-term average.
        """
        if not self._preview_buf:
            return None
        buf = list(self._preview_buf)
        ts_data = b"".join(buf[-recent_chunks:] if recent_chunks < len(buf) else buf)
        try:
            result = subprocess.run(
                [FFMPEG_BIN, "-hide_banner",
                 "-f", "mpegts", "-i", "pipe:0",
                 "-vn", "-af", "volumedetect",
                 "-f", "null", "-"],
                input=ts_data, capture_output=True, timeout=3,
            )
            for line in result.stderr.decode(errors="replace").splitlines():
                if "mean_volume:" in line:
                    val = line.split("mean_volume:")[-1].strip()
                    return float(val.split()[0])
        except Exception:
            pass
        return None

    def _detect_fps(self) -> int:
        """Probe the .ts file for video frame rate, defaulting to 10."""
        try:
            r = subprocess.run(
                ["ffprobe", "-v", "quiet", "-select_streams", "v:0",
                 "-show_entries", "stream=r_frame_rate",
                 "-of", "default=noprint_wrappers=1:nokey=1",
                 str(self.ts_path)],
                capture_output=True, timeout=5,
            )
            val = r.stdout.decode().strip()  # e.g. "10/1"
            if val and "/" in val:
                num, den = val.split("/")
                return max(1, round(int(num) / int(den)))
        except Exception:
            pass
        return 10

    def close(self) -> dict:
        """关闭 .ts 文件，remux 为 .mp4，删除临时文件。"""
        if self.ts_file and not self.ts_file.closed:
            self.ts_file.close()

        success = False
        if self.ts_path.exists() and self.media_chunks > 0:
            fps = self._detect_fps()
            try:
                # Re-encode video with forced constant frame rate to eliminate
                # timestamp gaps caused by V4L2 frame drops during recording.
                # ultrafast+crf22 is near-lossless for already-compressed H.264.
                result = subprocess.run(
                    [FFMPEG_BIN, "-y",
                     "-fflags", "+discardcorrupt",
                     "-i", str(self.ts_path),
                     "-c:v", "libx264", "-preset", "ultrafast", "-crf", "22",
                     "-r", str(fps),
                     "-c:a", "copy",
                     "-avoid_negative_ts", "make_zero",
                     "-movflags", "+faststart",
                     str(self.video_path)],
                    capture_output=True,
                    timeout=300,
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
