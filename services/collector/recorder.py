# services/collector/recorder.py
"""SessionRecorder v2：写 MPEG-TS，session 关闭时 remux 为 MP4。"""

import collections
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

FFMPEG_BIN = shutil.which("ffmpeg") or "ffmpeg"

# Rolling TS buffer kept for extract_audio_level (needs PAT/PMT context + ~30 chunks)
_AUDIO_BUF_CHUNKS = 256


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
        self._audio_buf: collections.deque = collections.deque(maxlen=_AUDIO_BUF_CHUNKS)

    def write_media(self, payload: bytes):
        """将 MPEG-TS 字节块写入临时 .ts 文件。"""
        self.ts_file.write(payload)
        self.ts_file.flush()
        self._audio_buf.append(payload)
        self.media_chunks += 1

    def extract_preview(self) -> Optional[bytes]:
        """Extract one JPEG from the live .ts file using -sseof seek.

        Reads from self.ts_path (the live .ts file being written) rather than a
        ring buffer of recent chunks.  This ensures SPS/PPS from the start of the
        stream is available to the decoder — the Rockchip h264_rkmpp encoder only
        emits SPS/PPS once at stream start, so mid-stream chunk buffers always fail
        with 'non-existing PPS 0 referenced'.  -sseof -2 seeks to 2 s before the
        current end, giving ~2-3 keyframes to choose from while keeping the seek
        and decode under 200 ms.
        """
        if self.media_chunks < 5:
            return None
        if not self.ts_path.exists():
            return None
        try:
            result = subprocess.run(
                [FFMPEG_BIN, "-y",
                 "-fflags", "+discardcorrupt",
                 "-sseof", "-2",
                 "-i", str(self.ts_path),
                 "-vf", r"select=eq(pict_type\,I)",
                 "-vframes", "1", "-fps_mode", "vfr",
                 "-update", "1",
                 "-f", "image2", "-c:v", "mjpeg", "-q:v", "5",
                 "pipe:1"],
                capture_output=True,
                timeout=4,
            )
            return result.stdout if result.returncode == 0 and result.stdout else None
        except Exception:
            return None

    def extract_audio_level(self, recent_chunks: int = 30) -> Optional[float]:
        """Compute instantaneous audio level (dBFS) via in-process pyav decode.

        Needs ~30 chunks to guarantee PAT/PMT is present for codec init, but
        computes RMS only on the last 8 decoded frames (~250 ms at 32 kHz/1024
        samples-per-frame) so the reading reflects the current level rather
        than a long average.  Each call takes ~15 ms (no subprocess overhead).
        """
        import io
        import av
        import numpy as np
        if len(self._audio_buf) < 20:
            return None
        buf = list(self._audio_buf)
        ts_data = b"".join(buf[-recent_chunks:] if recent_chunks < len(buf) else buf)
        try:
            frames = []
            container = av.open(io.BytesIO(ts_data), format="mpegts")
            for frame in container.decode(audio=0):
                frames.append(frame.to_ndarray().flatten().astype(np.float32))
            container.close()
            if not frames:
                return None
            # Use only the last 8 frames (~250 ms) for instantaneous level
            pcm = np.concatenate(frames[-8:])
            rms = float(np.sqrt(np.mean(pcm ** 2)))
            if rms > 0:
                return 20.0 * np.log10(rms)
        except Exception:
            pass
        return None

    def close(self) -> dict:
        """关闭 .ts 文件，remux 为 .mp4，删除临时文件。"""
        if self.ts_file and not self.ts_file.closed:
            self.ts_file.close()

        success = False
        if self.ts_path.exists() and self.media_chunks > 0:
            try:
                # Stream-copy remux: preserve original H.264 and AAC streams as-is.
                # Do NOT re-encode — the Rockchip h264_rkmpp stream is already
                # good H.264; re-encoding with libx264 introduces decode errors
                # ('corrupt decoded frame') because SPS/PPS from the start of the
                # MPEG-TS stream are not re-injected at every GOP boundary.
                result = subprocess.run(
                    [FFMPEG_BIN, "-y",
                     "-fflags", "+discardcorrupt",
                     "-i", str(self.ts_path),
                     "-c", "copy",
                     "-avoid_negative_ts", "make_zero",
                     "-movflags", "+faststart",
                     str(self.video_path)],
                    capture_output=True,
                    timeout=120,
                )
                success = (result.returncode == 0)
            except Exception:
                pass

        if self.ts_path.exists():
            self.ts_path.unlink()

        actual_resolution = None
        if success:
            try:
                r = subprocess.run(
                    ["ffprobe", "-v", "quiet", "-select_streams", "v:0",
                     "-show_entries", "stream=width,height",
                     "-of", "csv=p=0", str(self.video_path)],
                    capture_output=True, timeout=5,
                )
                if r.returncode == 0:
                    parts = r.stdout.decode().strip().split(",")
                    if len(parts) == 2:
                        actual_resolution = f"{parts[0].strip()}x{parts[1].strip()}"
            except Exception:
                pass

        return {
            "media_chunks": self.media_chunks,
            "file_mp4":     str(self.video_path) if success else None,
            "remux_ok":     success,
            "resolution":   actual_resolution,
        }
