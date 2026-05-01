import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

from services.collector.recorder import SessionRecorder


def test_recorder_creates_wav(tmp_path):
    rec = SessionRecorder(str(tmp_path), "20260501_000000")
    pcm = b'\x00\x01' * 3200  # 100ms at 32kHz stereo 16bit
    rec.write_audio(pcm)
    result = rec.close()
    assert os.path.exists(result["file_wav"])
    assert result["audio_frames"] == 1


def test_recorder_iframe_detection(tmp_path):
    rec = SessionRecorder(str(tmp_path), "20260501_000001")
    # Annex-B IDR NAL (type 5 = 0x65 & 0x1F)
    iframe = b'\x00\x00\x00\x01' + bytes([0x65]) + b'\x00' * 100
    pframe = b'\x00\x00\x00\x01' + bytes([0x61]) + b'\x00' * 50
    rec.write_video(iframe)
    assert rec._last_iframe == iframe
    rec.write_video(pframe)
    assert rec._last_iframe == iframe  # stays as last I-frame
    rec.close()


def test_preview_none_before_iframe(tmp_path):
    rec = SessionRecorder(str(tmp_path), "20260501_000002")
    assert rec.extract_preview() is None
    rec.close()
