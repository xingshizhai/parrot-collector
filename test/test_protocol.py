"""Unit tests for PARROT v1 protocol parser."""

import sys
import os
import unittest

# Ensure src is on the path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pc_collector.protocol import (
    MAGIC,
    VERSION,
    HEADER_SIZE,
    FrameType,
    ParrotFrame,
    crc16_ccitt,
    encode_frame,
    decode_frame,
    verify_crc,
)


class TestCRC16(unittest.TestCase):
    """Test CRC16-CCITT known values."""

    def test_empty_data(self):
        self.assertEqual(crc16_ccitt(b""), 0xFFFF)

    def test_123456789(self):
        # Standard CRC-16/CCITT-FALSE test vector
        self.assertEqual(crc16_ccitt(b"123456789"), 0x29B1)

    def test_single_byte(self):
        # Just verify it runs and returns a 16-bit value
        result = crc16_ccitt(b"\x00")
        self.assertIsInstance(result, int)
        self.assertLessEqual(result, 0xFFFF)

    def test_deterministic(self):
        data = b"hello world"
        self.assertEqual(crc16_ccitt(data), crc16_ccitt(data))


class TestEncodeDecodeRoundtrip(unittest.TestCase):
    """Test encode -> decode roundtrip for each frame type."""

    def test_video_frame(self):
        payload = bytes([0x00, 0x00, 0x00, 0x01, 0x67, 0x42, 0xC0, 0x1F])
        frame = encode_frame(FrameType.VIDEO, seq_num=1, timestamp=1700000000, payload=payload)
        decoded = decode_frame(frame)
        self.assertEqual(decoded.frame_type, FrameType.VIDEO)
        self.assertEqual(decoded.version, VERSION)
        self.assertEqual(decoded.seq_num, 1)
        self.assertEqual(decoded.timestamp, 1700000000)
        self.assertEqual(decoded.length, len(payload))
        self.assertEqual(decoded.payload, payload)

    def test_audio_frame(self):
        payload = b"\x00" * 1024  # 1024 bytes of PCM
        frame = encode_frame(FrameType.AUDIO, seq_num=42, timestamp=1700001000, payload=payload)
        decoded = decode_frame(frame)
        self.assertEqual(decoded.frame_type, FrameType.AUDIO)
        self.assertEqual(decoded.seq_num, 42)
        self.assertEqual(decoded.timestamp, 1700001000)
        self.assertEqual(decoded.length, 1024)
        self.assertEqual(decoded.payload, payload)

    def test_control_frame(self):
        payload = b'{"cmd": "start", "fps": 30}'
        frame = encode_frame(FrameType.CONTROL, seq_num=0, timestamp=1700002000, payload=payload)
        decoded = decode_frame(frame)
        self.assertEqual(decoded.frame_type, FrameType.CONTROL)
        self.assertEqual(decoded.seq_num, 0)
        self.assertEqual(decoded.payload, payload)

    def test_empty_payload(self):
        frame = encode_frame(FrameType.CONTROL, seq_num=5, timestamp=0, payload=b"")
        decoded = decode_frame(frame)
        self.assertEqual(decoded.length, 0)
        self.assertEqual(decoded.payload, b"")


class TestDecodeErrors(unittest.TestCase):
    """Test that decode_frame raises ValueError on bad data."""

    def test_too_short(self):
        with self.assertRaises(ValueError):
            decode_frame(b"short")

    def test_bad_magic(self):
        frame = encode_frame(FrameType.VIDEO, 0, 0, b"data")
        bad = bytearray(frame)
        bad[0] = 0x00
        with self.assertRaises(ValueError):
            decode_frame(bytes(bad))

    def test_bad_version(self):
        frame = encode_frame(FrameType.VIDEO, 0, 0, b"data")
        bad = bytearray(frame)
        bad[5] = 0x99  # corrupt version byte
        with self.assertRaises(ValueError):
            decode_frame(bytes(bad))

    def test_corrupted_crc(self):
        frame = encode_frame(FrameType.VIDEO, 0, 0, b"data")
        bad = bytearray(frame)
        # Corrupt a payload byte (CRC won't match)
        bad[HEADER_SIZE] ^= 0xFF
        with self.assertRaises(ValueError):
            decode_frame(bytes(bad))

    def test_payload_too_short(self):
        frame = encode_frame(FrameType.VIDEO, 0, 0, b"data")
        # Truncate payload so it's shorter than claimed length
        with self.assertRaises(ValueError):
            decode_frame(frame[:HEADER_SIZE + 2])


class TestVerifyCRC(unittest.TestCase):
    """Test CRC verification."""

    def test_valid_frame(self):
        frame = encode_frame(FrameType.VIDEO, 10, 12345, b"test data")
        self.assertTrue(verify_crc(frame))

    def test_corrupted_header(self):
        frame = encode_frame(FrameType.VIDEO, 10, 12345, b"test data")
        bad = bytearray(frame)
        bad[6] ^= 0xFF  # corrupt seq_num byte
        self.assertFalse(verify_crc(bytes(bad)))

    def test_corrupted_payload(self):
        frame = encode_frame(FrameType.VIDEO, 10, 12345, b"test data")
        bad = bytearray(frame)
        bad[HEADER_SIZE + 1] ^= 0xFF
        self.assertFalse(verify_crc(bytes(bad)))

    def test_too_short(self):
        self.assertFalse(verify_crc(b"abc"))


class TestControlFrameJSON(unittest.TestCase):
    """Test control frames with JSON payloads."""

    import json

    def test_json_roundtrip(self):
        msg = {"cmd": "config", "width": 1920, "height": 1080, "fps": 60}
        payload = self.json.dumps(msg).encode("utf-8")
        frame = encode_frame(FrameType.CONTROL, seq_num=1, timestamp=0, payload=payload)
        decoded = decode_frame(frame)
        received = self.json.loads(decoded.payload.decode("utf-8"))
        self.assertEqual(received, msg)

    def test_multiple_commands(self):
        commands = [
            '{"cmd":"start"}',
            '{"cmd":"stop"}',
            '{"cmd":"heartbeat","ts":12345}',
        ]
        for i, cmd in enumerate(commands):
            payload = cmd.encode("utf-8")
            frame = encode_frame(FrameType.CONTROL, seq_num=i, timestamp=0, payload=payload)
            decoded = decode_frame(frame)
            self.assertEqual(decoded.payload.decode("utf-8"), cmd)


if __name__ == "__main__":
    unittest.main()
