# services/collector/tests/test_recorder_v2.py
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

import pytest
from unittest.mock import patch, MagicMock
from services.collector.recorder import SessionRecorder


def test_write_media_creates_ts(tmp_path):
    """write_media 写入字节到 .ts 文件。"""
    rec = SessionRecorder(str(tmp_path), "20260502_000000")
    rec.write_media(b"fake_ts_data_1234")
    rec.write_media(b"more_ts_data")
    ts_path = rec.ts_path
    assert ts_path.exists()
    content = ts_path.read_bytes()
    assert b"fake_ts_data_1234" in content
    assert b"more_ts_data" in content
    rec.ts_file.close()


def test_last_ts_chunk_for_preview(tmp_path):
    """write_media 将 TS 块加入预览缓冲区，顺序与写入一致。"""
    rec = SessionRecorder(str(tmp_path), "20260502_000001")
    rec.write_media(b"chunk_1")
    rec.write_media(b"chunk_2")
    assert list(rec._preview_buf) == [b"chunk_1", b"chunk_2"]
    rec.ts_file.close()


def test_close_calls_remux(tmp_path):
    """close() 用 ffmpeg remux .ts → .mp4，删除临时 .ts。"""
    rec = SessionRecorder(str(tmp_path), "20260502_000002")
    rec.write_media(b"x" * 100)

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0)
        result = rec.close()

    assert mock_run.called
    cmd = mock_run.call_args[0][0]
    assert "ffmpeg" in cmd[0]
    assert "-c" in cmd
    assert "copy" in cmd
    assert result["file_mp4"].endswith(".mp4")
    # .ts 应该被删除
    assert not rec.ts_path.exists()


def test_extract_preview_no_chunk(tmp_path):
    """无 TS 块时 extract_preview 返回 None。"""
    rec = SessionRecorder(str(tmp_path), "20260502_000003")
    assert rec.extract_preview() is None
    rec.ts_file.close()
