# services/llm/transcriber.py
"""使用 Ollama whisper 模型进行语音转文字。"""

import base64
import logging
import os

import httpx

logger = logging.getLogger(__name__)
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")


async def transcribe(wav_path: str, model: str = "whisper") -> str:
    """调用 Ollama 转写音频，返回文本（失败返回空字符串）。"""
    if not os.path.exists(wav_path):
        return ""
    with open(wav_path, "rb") as f:
        audio_b64 = base64.b64encode(f.read()).decode()
    try:
        async with httpx.AsyncClient(timeout=60.0) as c:
            r = await c.post(f"{OLLAMA_URL}/api/generate",
                             json={"model": model, "prompt": "transcribe",
                                   "images": [audio_b64], "stream": False})
            return r.json().get("response", "").strip()
    except Exception as e:
        logger.error("Transcription failed: %s", e)
        return ""
