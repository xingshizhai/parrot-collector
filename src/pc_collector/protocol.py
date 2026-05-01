# 已移至 shared/protocol.py，此文件保留向后兼容导入。
from shared.protocol import *  # noqa: F401,F403
from shared.protocol import ParrotFrame, FrameType, decode_frame, verify_crc, HEADER_SIZE
