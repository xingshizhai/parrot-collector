"""
Audio feature extraction for parrot call analysis.

Extracts per-window audio features (RMS, MFCC, spectral centroid, ZCR,
spectral bandwidth) from WAV files and outputs JSON time series.
"""

import json
import os
from pathlib import Path

import librosa
import librosa.feature
import numpy as np


def extract_features(
    wav_path: str, window_ms: float = 100.0, hop_ms: float = 50.0
) -> list[dict]:
    """Extract audio features from WAV file.

    Args:
        wav_path: Path to input WAV file.
        window_ms: Analysis window length in milliseconds.
        hop_ms: Hop length between windows in milliseconds.

    Returns:
        List of dicts, one per analysis frame:
        [{"timestamp_ms": 0, "rms": 0.5, "mfcc": [...], "spectral_centroid": 1234.5,
          "zcr": 0.1, "spectral_bandwidth": 567.8}, ...]
    """
    y, sr = librosa.load(wav_path, sr=None)

    # Convert ms to frame counts
    frame_length = int(window_ms / 1000.0 * sr)
    hop_length = int(hop_ms / 1000.0 * sr)

    # Ensure frame_length is at least 2 for MFCC
    frame_length = max(frame_length, 2)

    # RMS energy
    rms = librosa.feature.rms(y=y, frame_length=frame_length, hop_length=hop_length)

    # MFCC (13 coefficients)
    mfccs = librosa.feature.mfcc(
        y=y, sr=sr, n_mfcc=13, n_fft=frame_length, hop_length=hop_length
    )

    # Spectral centroid
    spectral_centroid = librosa.feature.spectral_centroid(
        y=y, sr=sr, n_fft=frame_length, hop_length=hop_length
    )

    # Zero crossing rate
    zcr = librosa.feature.zero_crossing_rate(
        y=y, frame_length=frame_length, hop_length=hop_length
    )

    # Spectral bandwidth
    spectral_bandwidth = librosa.feature.spectral_bandwidth(
        y=y, sr=sr, n_fft=frame_length, hop_length=hop_length
    )

    # Number of frames
    n_frames = rms.shape[1]

    results = []
    for i in range(n_frames):
        timestamp_ms = round(i * hop_ms)
        results.append(
            {
                "timestamp_ms": timestamp_ms,
                "rms": float(np.mean(rms[:, i])),
                "mfcc": mfccs[:, i].tolist(),
                "spectral_centroid": float(spectral_centroid[0, i]),
                "zcr": float(zcr[0, i]),
                "spectral_bandwidth": float(spectral_bandwidth[0, i]),
            }
        )

    return results


def analyze_file(wav_path: str, output_path: str = None) -> str:
    """Analyze WAV file and write JSON feature timeline.

    Args:
        wav_path: Path to input WAV file.
        output_path: Path for output JSON. If None, derived from wav_path
                     by replacing .wav with _features.json.

    Returns:
        Path to the output JSON file.
    """
    if output_path is None:
        output_path = str(Path(wav_path).with_suffix("_features.json"))

    features = extract_features(wav_path)

    metadata = {
        "source_file": wav_path,
        "window_ms": 100.0,
        "hop_ms": 50.0,
        "num_frames": len(features),
        "features": features,
    }

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)

    return output_path


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Extract audio features from WAV files."
    )
    parser.add_argument("wav_path", help="Path to WAV file")
    parser.add_argument(
        "-o", "--output", default=None, help="Output JSON path (default: <input>_features.json)"
    )
    args = parser.parse_args()

    out = analyze_file(args.wav_path, args.output)
    print(f"Features written to: {out}")
