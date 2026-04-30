"""
WAV segmentation based on silence detection.

Splits WAV files into segments around active (non-silent) regions,
adding configurable context before and after each segment.
"""

import json
import os
import uuid
from pathlib import Path

import librosa
import librosa.feature
import numpy as np
import soundfile as sf


def find_silent_regions(
    wav_path: str,
    threshold_db: float = -50.0,
    min_silence_s: float = 2.0,
    window_ms: float = 100.0,
) -> list[dict]:
    """Find silent regions in WAV file.

    Args:
        wav_path: Path to input WAV file.
        threshold_db: RMS threshold in dBFS below which a window is silent.
        min_silence_s: Minimum duration (seconds) for a region to be considered silent.
        window_ms: Analysis window length in milliseconds.

    Returns:
        List of {"start_ms": N, "end_ms": N, "duration_ms": N} for each
        contiguous silent region >= min_silence_s.
    """
    y, sr = librosa.load(wav_path, sr=None)

    frame_length = max(int(window_ms / 1000.0 * sr), 2)
    hop_length = frame_length  # non-overlapping windows for silence detection

    rms = librosa.feature.rms(y=y, frame_length=frame_length, hop_length=hop_length)
    rms_db = librosa.amplitude_to_db(rms, ref=1.0).flatten()

    # Convert frame index to milliseconds
    total_duration_ms = len(y) / sr * 1000.0
    n_frames = len(rms_db)

    # Mark each frame as silent or not
    is_silent = rms_db < threshold_db

    # Find contiguous silent regions
    regions = []
    i = 0
    while i < n_frames:
        if is_silent[i]:
            start_frame = i
            while i < n_frames and is_silent[i]:
                i += 1
            end_frame = i

            start_ms = round(start_frame * (hop_length / sr) * 1000.0)
            end_ms = round(end_frame * (hop_length / sr) * 1000.0)
            end_ms = min(end_ms, int(total_duration_ms))
            duration_ms = end_ms - start_ms

            # Only include regions longer than min_silence_s
            if duration_ms >= min_silence_s * 1000:
                regions.append(
                    {
                        "start_ms": start_ms,
                        "end_ms": end_ms,
                        "duration_ms": duration_ms,
                    }
                )
        else:
            i += 1

    return regions


def segment_wav(
    wav_path: str,
    output_dir: str = None,
    threshold_db: float = -50.0,
    context_ms: int = 30000,
    min_silence_s: float = 2.0,
) -> list[dict]:
    """Split WAV into segments around active regions.

    Finds silent regions, then for each gap between silences (active region),
    extracts a segment with context_ms padding before and after.

    Args:
        wav_path: Path to input WAV file.
        output_dir: Directory for output WAV and JSON sidecar files.
                    Defaults to same directory as wav_path.
        threshold_db: RMS threshold for silence detection.
        context_ms: Milliseconds of context to include before/after each segment.
        min_silence_s: Minimum silence duration to mark a region boundary.

    Returns:
        List of segment metadata dicts:
        [{"segment_id": "...", "wav_path": "...", "sidecar_path": "...",
          "start_ms": N, "end_ms": N, "duration_ms": N, ...}, ...]
    """
    y, sr = librosa.load(wav_path, sr=None)
    total_duration_ms = int(len(y) / sr * 1000.0)

    silent_regions = find_silent_regions(
        wav_path, threshold_db=threshold_db, min_silence_s=min_silence_s
    )

    if output_dir is None:
        output_dir = str(Path(wav_path).parent)
    os.makedirs(output_dir, exist_ok=True)

    # Build active regions as gaps between silent regions
    active_regions = []

    if not silent_regions:
        # Entire file is active
        active_regions.append({"start_ms": 0, "end_ms": total_duration_ms})
    else:
        # Before first silent region
        if silent_regions[0]["start_ms"] > 0:
            active_regions.append(
                {"start_ms": 0, "end_ms": silent_regions[0]["start_ms"]}
            )

        # Between consecutive silent regions
        for i in range(len(silent_regions) - 1):
            gap_start = silent_regions[i]["end_ms"]
            gap_end = silent_regions[i + 1]["start_ms"]
            if gap_end > gap_start:
                active_regions.append({"start_ms": gap_start, "end_ms": gap_end})

        # After last silent region
        if silent_regions[-1]["end_ms"] < total_duration_ms:
            active_regions.append(
                {
                    "start_ms": silent_regions[-1]["end_ms"],
                    "end_ms": total_duration_ms,
                }
            )

    # Extract segments with context
    segments = []
    base_name = Path(wav_path).stem

    for region in active_regions:
        segment_id = f"{base_name}_{uuid.uuid4().hex[:8]}"

        # Apply context with bounds checking
        seg_start = max(0, region["start_ms"] - context_ms)
        seg_end = min(total_duration_ms, region["end_ms"] + context_ms)
        seg_duration = seg_end - seg_start

        # Convert ms to sample indices
        start_sample = int(seg_start / 1000.0 * sr)
        end_sample = int(seg_end / 1000.0 * sr)

        segment_audio = y[start_sample:end_sample]

        out_wav = os.path.join(output_dir, f"{segment_id}.wav")
        out_json = os.path.join(output_dir, f"{segment_id}.json")

        sf.write(out_wav, segment_audio, sr)

        metadata = {
            "segment_id": segment_id,
            "start_ms": seg_start,
            "end_ms": seg_end,
            "duration_ms": seg_duration,
            "active_start_ms": region["start_ms"],
            "active_end_ms": region["end_ms"],
            "context_ms": context_ms,
            "source_file": os.path.abspath(wav_path),
            "sample_rate": sr,
            "wav_path": os.path.abspath(out_wav),
            "sidecar_path": os.path.abspath(out_json),
        }

        with open(out_json, "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2)

        segments.append(metadata)

    return segments


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Segment WAV files based on silence detection."
    )
    parser.add_argument("wav_path", help="Path to WAV file")
    parser.add_argument(
        "-o", "--output-dir", default=None, help="Output directory"
    )
    parser.add_argument(
        "-t", "--threshold", type=float, default=-50.0,
        help="Silence threshold in dBFS (default: -50.0)"
    )
    parser.add_argument(
        "-c", "--context", type=int, default=30000,
        help="Context padding in ms before/after segment (default: 30000)"
    )
    parser.add_argument(
        "-m", "--min-silence", type=float, default=2.0,
        help="Minimum silence duration in seconds (default: 2.0)"
    )
    args = parser.parse_args()

    segments = segment_wav(
        args.wav_path,
        output_dir=args.output_dir,
        threshold_db=args.threshold,
        context_ms=args.context,
        min_silence_s=args.min_silence,
    )

    print(f"Extracted {len(segments)} segment(s):")
    for seg in segments:
        print(f"  {seg['segment_id']}: {seg['start_ms']}ms - {seg['end_ms']}ms "
              f"({seg['duration_ms']}ms)")
