# services/collector/tests/test_recorder_v2.py
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

import pytest
from unittest.mock import patch, MagicMock
from services.collector.recorder import SessionRecorder


def test_write_media_creates_ts(tmp_path):
    """write_media 仅把 188 字节对齐的 MPEG-TS 包写入磁盘。"""
    rec = SessionRecorder(str(tmp_path), "20260502_000000")
    pkt = bytes([0x47]) + bytes(187)
    rec.write_media(pkt * 3)
    ts_path = rec.ts_path
    assert ts_path.exists()
    content = ts_path.read_bytes()
    assert len(content) == 188 * 3
    assert content[0] == 0x47 and content[188] == 0x47
    rec.ts_file.close()


def test_last_ts_chunk_for_preview(tmp_path):
    """write_media 将 TS 块加入环形缓冲，顺序与写入一致。"""
    rec = SessionRecorder(str(tmp_path), "20260502_000001")
    rec.write_media(b"chunk_1")
    rec.write_media(b"chunk_2")
    assert list(rec._audio_buf) == [b"chunk_1", b"chunk_2"]
    rec.ts_file.close()


def test_close_calls_remux(tmp_path):
    """close() stream-copies .ts → .mp4, then ffprobe resolution, deletes .ts."""
    rec = SessionRecorder(str(tmp_path), "20260502_000002")
    rec.write_media(b"x" * 100)

    mock_ffmpeg = MagicMock(returncode=0, stdout=b"", stderr=b"")
    mock_ffprobe = MagicMock(returncode=0, stdout=b"320,240", stderr=b"")
    with patch("subprocess.run", side_effect=[mock_ffmpeg, mock_ffprobe]) as mock_run:
        result = rec.close()

    assert mock_run.call_count == 2
    remux_cmd = mock_run.call_args_list[0][0][0]
    assert "ffmpeg" in remux_cmd[0]
    # remux 首选无 -map（让 FFmpeg 自选流）；失败时才带 -map
    assert "-analyzeduration" in remux_cmd
    assert "-c:v" in remux_cmd
    assert "copy" in remux_cmd
    assert "-c:a" in remux_cmd
    assert "aac" in remux_cmd
    assert result["file_mp4"].endswith(".mp4")
    assert not rec.ts_path.exists()


def test_extract_preview_no_chunk(tmp_path):
    """无 TS 块时 extract_preview 返回 None。"""
    rec = SessionRecorder(str(tmp_path), "20260502_000003")
    assert rec.extract_preview() is None
    rec.ts_file.close()
