"""PARROT v1 binary protocol parser.

Frame format (18-byte header, big-endian):
    [0-3]   MAGIC:    0x50415252 ("PARR")
    [4]     TYPE:     0x01=H264 video(deprecated), 0x02=PCM audio(deprecated), 0x03=MPEG-TS media, 0xFF=control
    [5]     VERSION:  0x01
    [6-7]   SEQ_NUM:  uint16 per-frame-type counter
    [8-11]  TIMESTAMP: uint32 Unix ms
    [12-15] LENGTH:   uint32 payload length
    [16-17] CRC16:    CRC16-CCITT
    [18+]   PAYLOAD:  variable length
"""

import struct
from dataclasses import dataclass
from enum import IntEnum

MAGIC = 0x50415252
VERSION = 0x01
HEADER_SIZE = 18

# struct format: big-endian, magic(I) type(B) version(B) seq(H) timestamp(I) length(I) crc(H)
_HEADER_FMT = ">IBBHIIH"


class FrameType(IntEnum):
    VIDEO   = 0x01   # H.264 NALU — deprecated, retained for backward compatibility
    AUDIO   = 0x02   # PCM — deprecated, retained for backward compatibility
    MEDIA   = 0x03   # MPEG-TS segment (A/V combined, replaces VIDEO+AUDIO)
    CONTROL = 0xFF   # JSON control message


@dataclass
class ParrotFrame:
    frame_type: FrameType
    version: int
    seq_num: int
    timestamp: int   # Unix ms
    length: int       # payload length
    crc16: int
    payload: bytes


# CRC16-CCITT lookup table (polynomial 0x1021, init 0xFFFF)
_CRC16_TABLE = []

def _build_crc16_table():
    """Precompute CRC16-CCITT lookup table."""
    table = []
    for i in range(256):
        crc = i << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = (crc << 1) ^ 0x1021
            else:
                crc = crc << 1
            crc &= 0xFFFF
        table.append(crc)
    return table


_CRC16_TABLE = _build_crc16_table()


def crc16_ccitt(data: bytes) -> int:
    """Compute CRC16-CCITT (poly 0x1021, init 0xFFFF)."""
    crc = 0xFFFF
    for byte in data:
        crc = ((crc << 8) & 0xFFFF) ^ _CRC16_TABLE[(crc >> 8) ^ byte]
    return crc


def encode_frame(frame_type: FrameType, seq_num: int, timestamp: int, payload: bytes) -> bytes:
    """Encode a complete PARROT frame (header + payload)."""
    header_no_crc = struct.pack(">IBBHII",
                                MAGIC, frame_type, VERSION, seq_num,
                                timestamp, len(payload))
    crc = crc16_ccitt(header_no_crc + payload)
    header = struct.pack(_HEADER_FMT,
                         MAGIC, frame_type, VERSION, seq_num,
                         timestamp, len(payload), crc)
    return header + payload


def decode_frame(data: bytes) -> ParrotFrame:
    """Decode a PARROT frame from bytes.
    Raises ValueError on bad magic, version, or CRC.
    """
    if len(data) < HEADER_SIZE:
        raise ValueError(f"Frame too short: {len(data)} bytes, need at least {HEADER_SIZE}")

    magic, frame_type, version, seq_num, timestamp, length, crc = struct.unpack(
        _HEADER_FMT, data[:HEADER_SIZE]
    )

    if magic != MAGIC:
        raise ValueError(f"Bad magic: 0x{magic:08X}, expected 0x{MAGIC:08X}")

    if version != VERSION:
        raise ValueError(f"Bad version: {version}, expected {VERSION}")

    payload = data[HEADER_SIZE:]
    if len(payload) < length:
        raise ValueError(
            f"Payload too short: {len(payload)} bytes, expected {length}"
        )

    if not verify_crc(data):
        raise ValueError("CRC16 verification failed")

    return ParrotFrame(
        frame_type=FrameType(frame_type),
        version=version,
        seq_num=seq_num,
        timestamp=timestamp,
        length=length,
        crc16=crc,
        payload=payload[:length],
    )


def verify_crc(data: bytes) -> bool:
    """Verify CRC16 of a complete frame."""
    if len(data) < HEADER_SIZE:
        return False
    magic, frame_type, version, seq_num, timestamp, length, stored_crc = struct.unpack(
        _HEADER_FMT, data[:HEADER_SIZE]
    )
    computed_crc = crc16_ccitt(data[:16] + data[HEADER_SIZE:])
    return computed_crc == stored_crc
