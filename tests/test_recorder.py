"""Recorder unit tests: MP4 remux correctness and preview extraction.

These tests use FFmpeg to generate synthetic MPEG-TS (H.264 + AAC, 320x240,
10fps, 440Hz sine) that is representative of what the RK3568 device produces.
All tests run without any services and without a connected device.

Run with:  python -m pytest tests/test_recorder.py -v
"""

import json
import subprocess
from pathlib import Path

import pytest

from services.collector.recorder import SessionRecorder

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"

# Minimum JPEG size for a 320x240 image at q:v=5 — real images are 6-20 KB.
_MIN_JPEG_BYTES = 1_000
# Minimum MP4 file size for a 5-second recording.
_MIN_MP4_BYTES = 50_000


# ── fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def synthetic_ts(tmp_path_factory):
    """5-second MPEG-TS with H.264 video and AAC audio at 32kHz.

    Uses libx264 on the PC, which is functionally equivalent to the device's
    h264_rkmpp stream for our purposes: same container format, same codec, same
    AAC audio.  GOP=5 at 10fps → 0.5s keyframe interval (matches device config).
    """
    out = tmp_path_factory.mktemp("ts") / "synthetic.ts"
    r = subprocess.run(
        [FFMPEG, "-y",
         "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10",
         "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=32000",
         "-c:v", "libx264", "-preset", "ultrafast", "-g", "5", "-t", "5",
         "-c:a", "aac", "-b:a", "64k", "-ar", "32000",
         "-f", "mpegts", str(out)],
        capture_output=True,
    )
    assert r.returncode == 0, f"ffmpeg failed: {r.stderr.decode()[-500:]}"
    return out


@pytest.fixture
def recorder(tmp_path, synthetic_ts):
    """SessionRecorder loaded with 5 s of synthetic TS data."""
    rec = SessionRecorder(str(tmp_path), "20260508_120000")
    data = synthetic_ts.read_bytes()
    chunk = 4096
    for i in range(0, len(data), chunk):
        rec.write_media(data[i:i + chunk])
    yield rec
    # Ensure .ts is cleaned up even if a test doesn't call close()
    if rec.ts_path.exists():
        rec.ts_path.unlink(missing_ok=True)


# ── helpers ───────────────────────────────────────────────────────────────────


def _probe_streams(mp4_path: Path) -> list[dict]:
    r = subprocess.run(
        [FFPROBE, "-v", "quiet", "-print_format", "json", "-show_streams",
         str(mp4_path)],
        capture_output=True,
    )
    assert r.returncode == 0, f"ffprobe failed: {r.stderr.decode()}"
    return json.loads(r.stdout)["streams"]


def _stream_by_type(streams: list[dict], codec_type: str) -> dict | None:
    return next((s for s in streams if s["codec_type"] == codec_type), None)


# ── MP4 remux tests ───────────────────────────────────────────────────────────


def test_close_produces_mp4(recorder, tmp_path):
    result = recorder.close()

    assert result["remux_ok"], "close() should report remux_ok=True"
    assert result["file_mp4"] is not None, "file_mp4 path should be set"
    mp4 = Path(result["file_mp4"])
    assert mp4.exists(), "MP4 file should exist on disk"
    assert mp4.stat().st_size >= _MIN_MP4_BYTES, "MP4 too small — likely empty"


def test_mp4_has_video_stream(recorder):
    result = recorder.close()
    streams = _probe_streams(Path(result["file_mp4"]))
    video = _stream_by_type(streams, "video")
    assert video is not None, "MP4 must contain a video stream"
    assert video["codec_name"] == "h264", f"Expected h264, got {video['codec_name']}"


def test_mp4_has_audio_stream(recorder):
    result = recorder.close()
    streams = _probe_streams(Path(result["file_mp4"]))
    audio = _stream_by_type(streams, "audio")
    assert audio is not None, "MP4 must contain an audio stream"
    assert audio["codec_name"] == "aac", f"Expected aac, got {audio['codec_name']}"


def test_mp4_duration_approx_5s(recorder):
    result = recorder.close()
    streams = _probe_streams(Path(result["file_mp4"]))
    video = _stream_by_type(streams, "video")
    duration = float(video["duration"])
    assert 4.0 <= duration <= 6.0, f"Video duration {duration:.2f}s should be ~5s"


def test_mp4_resolution_reported(recorder):
    result = recorder.close()
    assert result["resolution"] == "320x240", (
        f"Expected '320x240', got '{result['resolution']}'")


def test_ts_deleted_after_close(recorder):
    ts_path = recorder.ts_path
    assert ts_path.exists(), "TS should exist before close()"
    recorder.close()
    assert not ts_path.exists(), ".ts file should be deleted after successful remux"


def test_close_empty_recorder(tmp_path):
    rec = SessionRecorder(str(tmp_path), "20260508_empty")
    result = rec.close()
    # No media chunks — remux is skipped, not an error
    assert result["media_chunks"] == 0
    assert result["file_mp4"] is None
    assert result["remux_ok"] is False


# ── Preview tests ──────────────────────────────────────────────────────────────


def test_preview_returns_bytes(recorder):
    jpeg = recorder.extract_preview()
    assert jpeg is not None, "extract_preview() should return JPEG bytes"
    assert isinstance(jpeg, bytes)
    assert len(jpeg) >= _MIN_JPEG_BYTES, f"JPEG too small: {len(jpeg)} bytes"


def test_preview_is_valid_jpeg(recorder):
    jpeg = recorder.extract_preview()
    assert jpeg is not None
    assert jpeg[:2] == b"\xff\xd8", "JPEG must start with SOI marker FF D8"
    assert jpeg[-2:] == b"\xff\xd9", "JPEG must end with EOI marker FF D9"


def test_preview_decodable_by_ffprobe(recorder, tmp_path):
    jpeg = recorder.extract_preview()
    assert jpeg is not None
    out = tmp_path / "preview.jpg"
    out.write_bytes(jpeg)
    r = subprocess.run(
        [FFPROBE, "-v", "quiet", "-print_format", "json", "-show_streams",
         str(out)],
        capture_output=True,
    )
    assert r.returncode == 0, "ffprobe should read the JPEG without error"
    streams = json.loads(r.stdout)["streams"]
    assert streams[0]["codec_name"] == "mjpeg", "Should be MJPEG-encoded frame"
    w, h = streams[0]["width"], streams[0]["height"]
    assert w == 320 and h == 240, f"Frame size should be 320x240, got {w}x{h}"


def test_preview_before_enough_chunks(tmp_path):
    rec = SessionRecorder(str(tmp_path), "20260508_few")
    # Write only 3 chunks — below extract_preview threshold (media_chunks < 10)
    for _ in range(3):
        rec.write_media(b"\x00" * 4096)
    jpeg = rec.extract_preview()
    assert jpeg is None, "Should return None when fewer than 10 chunks written"
    rec.ts_path.unlink(missing_ok=True)


def test_preview_multiple_calls_succeed(recorder):
    for _ in range(3):
        jpeg = recorder.extract_preview()
        assert jpeg is not None, "Repeated calls to extract_preview() should all succeed"
    recorder.close()


# ── Audio level tests ──────────────────────────────────────────────────────────


def test_audio_level_returns_float(recorder):
    pytest.importorskip("av", reason="PyAV required for extract_audio_level")
    level = recorder.extract_audio_level()
    assert level is not None, "extract_audio_level() should return a float"
    assert isinstance(level, float)


def test_audio_level_in_plausible_range(recorder):
    pytest.importorskip("av", reason="PyAV required for extract_audio_level")
    level = recorder.extract_audio_level()
    assert level is not None
    # Synthetic 440Hz sine at full scale: level around -3 dBFS.
    # In practice lavfi sine is moderate, so allow -60 to 0.
    assert -60.0 <= level <= 0.0, f"dBFS level {level:.1f} outside plausible range"


def test_audio_level_not_silence(recorder):
    pytest.importorskip("av", reason="PyAV required for extract_audio_level")
    level = recorder.extract_audio_level()
    assert level is not None
    # The synthetic stream has a real sine tone; it should not read as near-silence.
    assert level > -50.0, f"Audio level {level:.1f} dBFS is too low — sounds like silence or noise"
