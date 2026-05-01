# services/processor/segmentation.py
"""静音切割（移植自 tools/analyze/segment.py 核心逻辑）。"""

import logging
import uuid
from pathlib import Path
from typing import Callable, Optional

import numpy as np

logger = logging.getLogger(__name__)


def segment_wav(wav_path: str, output_dir: str,
                threshold_db: float = -50.0,
                min_silence_s: float = 2.0,
                context_ms: int = 500,
                progress_cb: Optional[Callable] = None) -> list[dict]:
    """按静音分割 WAV，返回片段元数据列表。"""
    import librosa
    import soundfile as sf

    y, sr = librosa.load(wav_path, sr=None, mono=True)
    frame_len = int(sr * 0.05)
    hop_len   = frame_len // 2

    rms    = librosa.feature.rms(y=y, frame_length=frame_len, hop_length=hop_len)[0]
    rms_db = 20 * np.log10(np.clip(rms, 1e-10, None))
    is_silent = rms_db < threshold_db
    min_frames = int(min_silence_s * sr / hop_len)

    in_silence, silence_count, active_regions, start = True, 0, [], 0
    for i, silent in enumerate(is_silent):
        if silent:
            if not in_silence:
                silence_count += 1
                if silence_count >= min_frames:
                    end_ms = int(i * hop_len / sr * 1000)
                    active_regions.append((start, end_ms))
                    in_silence = True
        else:
            if in_silence:
                start = max(0, int((i * hop_len / sr * 1000) - context_ms))
                in_silence = False
                silence_count = 0
    if not in_silence:
        active_regions.append((start, int(len(y) / sr * 1000)))
    if not active_regions:
        active_regions = [(0, int(len(y) / sr * 1000))]

    Path(output_dir).mkdir(parents=True, exist_ok=True)
    base = Path(wav_path).stem
    segments = []
    for idx, (start_ms, end_ms) in enumerate(active_regions):
        seg_id   = str(uuid.uuid4())[:8]
        seg_path = str(Path(output_dir) / f"{base}_{seg_id}.wav")
        s_idx = int(start_ms / 1000 * sr)
        e_idx = min(int(end_ms / 1000 * sr), len(y))
        sf.write(seg_path, y[s_idx:e_idx], sr)
        segments.append({
            "segment_id": seg_id,
            "start_ms":   start_ms,
            "end_ms":     end_ms,
            "duration_ms": end_ms - start_ms,
            "file_wav":   seg_path,
        })
        if progress_cb:
            progress_cb(int((idx + 1) / len(active_regions) * 100), "segmenting")

    return segments
