"""
Video motion analysis for parrot cage monitoring.

Extracts motion features from MP4 files using frame differencing.
Outputs JSON time series of motion activity for timeline synchronization.
"""

import json
from pathlib import Path

import cv2
import numpy as np


def extract_frames(video_path: str, interval_ms: float = 1000.0) -> list[tuple]:
    """Extract frames from video at given interval.

    Args:
        video_path: Path to input MP4 file.
        interval_ms: Time interval between extracted frames in milliseconds.

    Returns:
        List of (timestamp_ms, frame) tuples where frame is a BGR numpy array.
    """
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError(f"Cannot open video: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS)
    if fps <= 0:
        raise ValueError(f"Invalid FPS ({fps}) reported for: {video_path}")

    interval_frames = int(interval_ms / 1000.0 * fps)
    interval_frames = max(interval_frames, 1)

    frames = []
    frame_idx = 0

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        if frame_idx % interval_frames == 0:
            timestamp_ms = round(frame_idx / fps * 1000.0)
            frames.append((timestamp_ms, frame))

        frame_idx += 1

    cap.release()
    return frames


def detect_motion(video_path: str, interval_ms: float = 1000.0) -> list[dict]:
    """Analyze video for motion activity.

    Uses frame differencing on grayscale images to detect pixel-level changes
    between consecutive sampled frames.

    Args:
        video_path: Path to input MP4 file.
        interval_ms: Time interval between analyzed frames in milliseconds.

    Returns:
        List of dicts:
        [{"timestamp_ms": N, "frame_diff": 0.05, "motion_active": True}, ...]

        frame_diff is normalized mean pixel difference (0.0 to 1.0).
        motion_active is True when frame_diff > 0.02.
    """
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError(f"Cannot open video: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS)
    if fps <= 0:
        raise ValueError(f"Invalid FPS ({fps}) reported for: {video_path}")

    interval_frames = int(interval_ms / 1000.0 * fps)
    interval_frames = max(interval_frames, 1)

    threshold = 0.02  # Normalized motion threshold

    results = []
    prev_gray = None
    frame_idx = 0

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        if frame_idx % interval_frames == 0:
            timestamp_ms = round(frame_idx / fps * 1000.0)
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

            if prev_gray is not None:
                diff = cv2.absdiff(prev_gray, gray)
                frame_diff = float(np.mean(diff)) / 255.0

                results.append(
                    {
                        "timestamp_ms": timestamp_ms,
                        "frame_diff": round(frame_diff, 6),
                        "motion_active": frame_diff > threshold,
                    }
                )
            else:
                # First frame: no comparison possible, record baseline
                results.append(
                    {
                        "timestamp_ms": timestamp_ms,
                        "frame_diff": 0.0,
                        "motion_active": False,
                    }
                )

            prev_gray = gray

        frame_idx += 1

    cap.release()
    return results


def analyze_video(video_path: str, output_path: str = None) -> str:
    """Analyze video and write JSON motion timeline.

    Args:
        video_path: Path to input MP4 file.
        output_path: Path for output JSON. If None, derived from video_path
                     by replacing .mp4 with _motion.json.

    Returns:
        Path to the output JSON file.
    """
    if output_path is None:
        output_path = str(Path(video_path).with_suffix("_motion.json"))

    motion_data = detect_motion(video_path)

    metadata = {
        "source_file": video_path,
        "interval_ms": 1000.0,
        "num_samples": len(motion_data),
        "motion_events": motion_data,
    }

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)

    return output_path


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Extract motion features from MP4 video files."
    )
    parser.add_argument("video_path", help="Path to MP4 file")
    parser.add_argument(
        "-i", "--interval", type=float, default=1000.0,
        help="Sampling interval in milliseconds (default: 1000)"
    )
    parser.add_argument(
        "-o", "--output", default=None,
        help="Output JSON path (default: <input>_motion.json)"
    )
    args = parser.parse_args()

    out = analyze_video(args.video_path, args.output)
    print(f"Motion data written to: {out}")
