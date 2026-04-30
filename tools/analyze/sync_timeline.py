"""
Timeline synchronization for audio and video analysis.

Merges audio feature timelines and video motion timelines into a unified
multi-modal timeline, matching entries by timestamp with configurable tolerance.
"""

import json
from pathlib import Path


def load_timeline(timeline_path: str) -> list[dict]:
    """Load a JSON timeline (audio features or video motion).

    Args:
        timeline_path: Path to JSON file containing a list of timeline entries.

    Returns:
        List of timeline entry dicts.
    """
    with open(timeline_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    # Handle wrapped format (metadata with "features" or "motion_events" key)
    if isinstance(data, dict):
        for key in ("features", "motion_events"):
            if key in data:
                return data[key]
        raise ValueError(f"Unknown timeline format: keys are {list(data.keys())}")

    return data


def sync_timeline(
    audio_features_path: str,
    video_features_path: str,
    output_path: str = None,
    tolerance_ms: float = 500.0,
) -> str:
    """Load audio and video timelines, merge by timestamp.

    For each audio feature entry, finds the nearest video motion entry
    within tolerance_ms. Entries that have no matching counterpart are
    still included with null for the missing modality.

    Args:
        audio_features_path: Path to audio features JSON.
        video_features_path: Path to video motion features JSON.
        output_path: Path for output JSON. If None, derived from
                     audio_features_path by replacing _features.json
                     with _synced.json.
        tolerance_ms: Maximum timestamp difference (ms) to consider
                      entries as matching (default: 500).

    Returns:
        Path to the output JSON file.
    """
    audio_timeline = load_timeline(audio_features_path)
    video_timeline = load_timeline(video_features_path)

    if output_path is None:
        audio_path = Path(audio_features_path)
        output_path = str(audio_path.with_name(
            audio_path.stem.replace("_features", "_synced") + audio_path.suffix
        ))

    merged = []
    video_idx = 0
    video_len = len(video_timeline)

    for audio_entry in audio_timeline:
        audio_ts = audio_entry.get("timestamp_ms")

        # Find nearest video entry within tolerance
        best_video_entry = None
        best_diff = float("inf")

        # Search forward from current position (timelines are sorted)
        search_start = max(0, video_idx - 1)
        for vi in range(search_start, video_len):
            video_ts = video_timeline[vi].get("timestamp_ms")
            diff = abs(video_ts - audio_ts)

            if diff > tolerance_ms and video_ts > audio_ts:
                # Past the tolerance window, no need to search further
                break

            if diff < best_diff:
                best_diff = diff
                best_video_entry = video_timeline[vi]
                video_idx = vi

        # Build merged entry
        merged_entry = {"timestamp_ms": audio_ts}
        merged_entry["audio_features"] = {
            k: v for k, v in audio_entry.items() if k != "timestamp_ms"
        }

        if best_video_entry is not None:
            merged_entry["video_features"] = {
                k: v for k, v in best_video_entry.items() if k != "timestamp_ms"
            }
        else:
            merged_entry["video_features"] = None

        merged.append(merged_entry)

    # Include video-only entries that have no audio counterpart
    audio_timestamps = {e.get("timestamp_ms") for e in audio_timeline}
    for video_entry in video_timeline:
        video_ts = video_entry.get("timestamp_ms")
        # Check if this video entry is already covered by an audio entry
        already_covered = any(
            abs(e["timestamp_ms"] - video_ts) <= tolerance_ms for e in merged
        )
        if not already_covered:
            merged_entry = {"timestamp_ms": video_ts}
            merged_entry["audio_features"] = None
            merged_entry["video_features"] = {
                k: v for k, v in video_entry.items() if k != "timestamp_ms"
            }
            merged.append(merged_entry)

    # Sort by timestamp
    merged.sort(key=lambda e: e["timestamp_ms"])

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2)

    return output_path


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Merge audio and video timelines into a unified timeline."
    )
    parser.add_argument("audio_features_path", help="Path to audio features JSON")
    parser.add_argument("video_features_path", help="Path to video motion JSON")
    parser.add_argument(
        "-o", "--output", default=None,
        help="Output JSON path (default: <audio>_synced.json)"
    )
    parser.add_argument(
        "-t", "--tolerance", type=float, default=500.0,
        help="Matching tolerance in milliseconds (default: 500)"
    )
    args = parser.parse_args()

    out = sync_timeline(
        args.audio_features_path,
        args.video_features_path,
        args.output,
        args.tolerance,
    )
    print(f"Synced timeline written to: {out}")
