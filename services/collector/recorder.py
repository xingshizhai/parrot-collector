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

# MPEG-TS 固定包长；MEDIA 载荷若不是 188 的整数倍就写入磁盘，会在包中缝撕开
# PES，常见症状是 MP4 里音频嘟嘟/爆音。写入前对齐到整包，尾部在 close 时再刷出。
_MPEG_TS_PKT = 188


def remux_ts_to_mp4(ts_path: Path, mp4_path: Path, timeout: int = 120) -> bool:
    """MPEG-TS → MP4：视频 copy，音频编码为 AAC-LC。

    设备端 TS 内音频一般为 MP2（RK：pcm 直灌 mpegts 易坏；AAC-in-TS 在 PC 上常呈噪音）。
    仍兼容 AAC 等其它编码。Rockchip 部分 TS 里音轨序号/节目与
    桌面 FFmpeg 预期不一致：若固定 ``-map 0:a:0`` 可能指到空流（导出 AAC 全静音），
    或 map 失败走 ``-an`` 仅视频。此处按多种策略依次尝试；仅在前几种均失败时才
    生成无音轨 MP4。
    """
    head = [
        FFMPEG_BIN, "-y",
        "-fflags", "+discardcorrupt+genpts",
        "-analyzeduration", "100M",
        "-probesize", "100M",
        "-i", str(ts_path),
    ]
    tail = [
        "-avoid_negative_ts", "make_zero",
        "-movflags", "+faststart",
        str(mp4_path),
    ]
    enc_a = ["-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-profile:a", "aac_low"]
    strategies = [
        # 让 FFmpeg 自选流（对 RK 的 H264+AAC TS 往往最稳）
        head + enc_a + tail,
        head + ["-map", "0:v:0", "-map", "0:a:0"] + enc_a + tail,
        head + ["-map", "0:v:0", "-map", "0:a"] + enc_a + tail,
    ]
    for cmd in strategies:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        if r.returncode == 0:
            return True
    fallback = head + ["-map", "0:v:0", "-c:v", "copy", "-an"] + tail
    r2 = subprocess.run(fallback, capture_output=True, timeout=timeout)
    return r2.returncode == 0


class SessionRecorder:
    # Whole-file preview is bounded so FFmpeg does not read unbounded growth.
    _PREVIEW_MAX_WHOLE_BYTES = 24 * 1024 * 1024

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
        self._ts_rem: bytes = b""

    def write_media(self, payload: bytes):
        """将 MPEG-TS 字节块写入临时 .ts 文件（仅写入 188 字节对齐的整包）。"""
        buf = self._ts_rem + payload
        n = (len(buf) // _MPEG_TS_PKT) * _MPEG_TS_PKT
        if n:
            self.ts_file.write(buf[:n])
            self.ts_file.flush()
        self._ts_rem = buf[n:]
        self._audio_buf.append(payload)
        self.media_chunks += 1

    def extract_preview(self) -> Optional[bytes]:
        """Extract the most recent keyframe as JPEG.

        Previously we concatenated the first 32 KB of the .ts with a tail slice.
        That leaves a **discontinuity** in the middle of the MPEG-TS bitstream;
        the demuxer then feeds H.264 slices without valid references, which
        matches the classic artifact: upper part of the frame OK, lower part
        smeared / one row repeated.

        Strategy:
        - While the file is still small, decode from **path** over the **entire**
          contiguous stream (``0 .. safe_end`` snapshot via ``-t``), so PAT/PMT
          and Rockchip SPS/PPS at t=0 stay aligned with all following packets.
        - For larger files, decode from path with ``-sseof`` (seek from end) so
          FFmpeg still opens the file normally and keeps extradata from the
          start of the stream before jumping near the tail (avoids the concat
          bug; very long sessions may still be weaker on some firmware).
        - ``select=eq(pict_type\\,I),reverse,select=eq(n\\,0)`` yields the **last**
          intra frame (live preview), not the first GOP of the file.
        - ``-an`` skips audio so preview work cannot be slowed or skewed by AAC.
        """
        if self.media_chunks < 10:
            return None
        if not self.ts_path.exists():
            return None
        tmp = self.ts_path.with_suffix(".preview.jpg")
        try:
            safe_end = self.ts_path.stat().st_size
            if safe_end < 18 * 10:
                return None
            path = str(self.ts_path)
            # File grows during capture; stat() limits how much FFmpeg will see on disk.
            if safe_end <= self._PREVIEW_MAX_WHOLE_BYTES:
                cmd = [
                    FFMPEG_BIN, "-y", "-hide_banner", "-loglevel", "error",
                    "-fflags", "+discardcorrupt+genpts",
                    "-i", path,
                    "-an",
                    "-vf", r"select=eq(pict_type\,I),reverse,select=eq(n\,0)",
                    "-frames:v", "1",
                    "-f", "image2", "-c:v", "mjpeg", "-q:v", "5",
                    str(tmp),
                ]
                result = subprocess.run(
                    cmd,
                    capture_output=True,
                    timeout=30,
                )
            else:
                cmd = [
                    FFMPEG_BIN, "-y", "-hide_banner", "-loglevel", "error",
                    "-fflags", "+discardcorrupt+genpts",
                    "-sseof", "-25",
                    "-i", path,
                    "-an",
                    "-vf", r"select=eq(pict_type\,I),reverse,select=eq(n\,0)",
                    "-frames:v", "1",
                    "-f", "image2", "-c:v", "mjpeg", "-q:v", "5",
                    str(tmp),
                ]
                result = subprocess.run(
                    cmd,
                    capture_output=True,
                    timeout=45,
                )
            if result.returncode == 0 and tmp.exists():
                jpeg = tmp.read_bytes()
                return jpeg if len(jpeg) > 1_000 else None
        except Exception:
            pass
        finally:
            tmp.unlink(missing_ok=True)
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
            if self._ts_rem:
                self.ts_file.write(self._ts_rem)
                self.ts_file.flush()
                self._ts_rem = b""
            self.ts_file.close()

        success = False
        if self.ts_path.exists() and self.media_chunks > 0:
            try:
                success = remux_ts_to_mp4(self.ts_path, self.video_path, timeout=120)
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
