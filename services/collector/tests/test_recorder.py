import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

from services.collector.recorder import SessionRecorder


def test_recorder_creates_ts(tmp_path):
    """write_media 写入字节到 .ts 文件（新 API 替换原 write_audio 测试）。"""
    rec = SessionRecorder(str(tmp_path), "20260501_000000")
    rec.write_media(b'\x00\x01' * 3200)
    assert rec.ts_path.exists()
    assert rec.media_chunks == 1
    rec.ts_file.close()


def test_recorder_last_ts_chunk(tmp_path):
    """write_media 保存最新 TS 块（替换原 iframe 检测测试）。"""
    rec = SessionRecorder(str(tmp_path), "20260501_000001")
    chunk1 = b'\x47\x40\x00\x10' + b'\x00' * 100  # fake TS packet
    chunk2 = b'\x47\x40\x11\x10' + b'\x00' * 50
    rec.write_media(chunk1)
    assert rec._last_ts_chunk == chunk1
    rec.write_media(chunk2)
    assert rec._last_ts_chunk == chunk2  # always latest chunk
    rec.ts_file.close()


def test_preview_none_before_media(tmp_path):
    """无 TS 块时 extract_preview 返回 None。"""
    rec = SessionRecorder(str(tmp_path), "20260501_000002")
    assert rec.extract_preview() is None
    rec.ts_file.close()
