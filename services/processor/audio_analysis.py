# services/processor/audio_analysis.py
"""音频特征提取（移植自 tools/analyze/audio_analysis.py 核心逻辑）。"""

import json
import logging
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger(__name__)

WINDOW_MS = 100
HOP_MS = 50


def extract_features(wav_path: str, output_json: Optional[str] = None,
                     progress_cb: Optional[Callable] = None) -> dict:
    """从 WAV 文件提取音频特征（RMS, MFCC, 频谱质心, ZCR）。"""
    import librosa
    import numpy as np

    y, sr = librosa.load(wav_path, sr=None, mono=True)
    hop_len = int(sr * HOP_MS / 1000)
    win_len = int(sr * WINDOW_MS / 1000)
    n_mfcc = 13

    mfccs    = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=n_mfcc,
                                     n_fft=win_len, hop_length=hop_len)
    rms      = librosa.feature.rms(y=y, frame_length=win_len, hop_length=hop_len)[0]
    centroid = librosa.feature.spectral_centroid(y=y, sr=sr,
                                                  n_fft=win_len, hop_length=hop_len)[0]
    zcr      = librosa.feature.zero_crossing_rate(y, frame_length=win_len,
                                                   hop_length=hop_len)[0]

    n_frames = mfccs.shape[1]
    frames = []
    for i in range(n_frames):
        frames.append({
            "time_ms":  int(i * HOP_MS),
            "rms":      float(rms[i]),
            "mfcc":     [float(mfccs[j][i]) for j in range(n_mfcc)],
            "centroid": float(centroid[i]),
            "zcr":      float(zcr[i]),
        })
        if progress_cb and i % 500 == 0:
            progress_cb(int(i / n_frames * 80), "extracting_features")

    result = {
        "frames":      frames,
        "duration_s":  float(len(y) / sr),
        "sample_rate": int(sr),
        "n_frames":    n_frames,
        "source_file": wav_path,
    }
    if output_json:
        Path(output_json).write_text(json.dumps(result))
    if progress_cb:
        progress_cb(100, "done")
    return result
