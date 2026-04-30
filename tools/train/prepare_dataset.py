"""Prepare training dataset from SQLite database for parrot sound classification."""

import json
import os
import sys
import numpy as np
from pathlib import Path
from typing import Dict, List, Tuple

import librosa
import librosa.feature

# Add project root to path so tools.common is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from tools.common.db import ParrotDB


def extract_log_mel(
    wav_path: str,
    n_mels: int = 128,
    win_ms: float = 25.0,
    hop_ms: float = 10.0,
) -> np.ndarray:
    """Extract Log-Mel spectrogram from WAV file.

    Args:
        wav_path: Path to input WAV file.
        n_mels: Number of Mel filterbank channels.
        win_ms: Window length in milliseconds.
        hop_ms: Hop length in milliseconds.

    Returns:
        2D numpy array of shape (n_mels, time_frames) containing the
        Log-Mel spectrogram (dB scale).
    """
    y, sr = librosa.load(wav_path, sr=None)

    # Convert ms to sample counts
    win_length = int(round(win_ms / 1000.0 * sr))
    hop_length = int(round(hop_ms / 1000.0 * sr))

    # Ensure win_length is at least 2 and is valid for n_fft
    n_fft = max(win_length, 2)

    mel_spec = librosa.feature.melspectrogram(
        y=y,
        sr=sr,
        n_mels=n_mels,
        n_fft=n_fft,
        hop_length=hop_length,
        win_length=win_length,
    )

    log_mel = librosa.power_to_db(mel_spec, ref=np.max)
    return log_mel


def _load_features(
    segment_file_path: str,
    n_mels: int = 128,
    win_ms: float = 25.0,
    hop_ms: float = 10.0,
) -> np.ndarray:
    """Extract Log-Mel features for a single segment WAV file.

    Wraps extract_log_mel with error handling. Returns None on failure.
    """
    try:
        return extract_log_mel(segment_file_path, n_mels=n_mels, win_ms=win_ms, hop_ms=hop_ms)
    except Exception as e:
        print(f"  WARNING: Failed to extract features from {segment_file_path}: {e}")
        return None


def _stratified_split(
    items: List[dict],
    test_split: float = 0.1,
    val_split: float = 0.1,
) -> Tuple[List[dict], List[dict], List[dict]]:
    """Split items into train/val/test sets preserving class balance.

    Args:
        items: List of dicts with 'label' key.
        test_split: Fraction of data for testing.
        val_split: Fraction of data for validation.

    Returns:
        (train, val, test) lists of item dicts.
    """
    # Group by class
    by_class: Dict[str, List[dict]] = {}
    for item in items:
        label = item["label"]
        by_class.setdefault(label, []).append(item)

    train, val, test = [], [], []

    for label, group in by_class.items():
        np.random.shuffle(group)
        n = len(group)
        n_test = max(1, int(n * test_split))
        n_val = max(1, int(n * val_split))

        test.extend(group[:n_test])
        val.extend(group[n_test : n_test + n_val])
        train.extend(group[n_test + n_val :])

    return train, val, test


def prepare_dataset(
    db_path: str,
    output_dir: str,
    test_split: float = 0.1,
    val_split: float = 0.1,
) -> dict:
    """Load labeled segments from ParrotDB, extract Log-Mel features, split into train/val/test.

    For each labeled segment in the database:
    1. Resolve the WAV file path (stored in segments.file_path).
    2. Extract a Log-Mel spectrogram via extract_log_mel().
    3. Store metadata (feature shape is saved to manifest; actual features
       are loaded at training time from the WAV files).

    Args:
        db_path: Path to the SQLite database file.
        output_dir: Directory to write manifest.json and label_map.json.
        test_split: Fraction of data reserved for testing.
        val_split: Fraction of data reserved for validation.

    Returns:
        Manifest dict:
        {
            "train": [{"wav_path": ..., "label": ..., "label_id": ..., "feature_shape": [...]}],
            "val": [...],
            "test": [...],
            "classes": ["parrot_call", "human_voice", "ambient_noise"],
            "label_map": {"parrot_call": 0, "human_voice": 1, "ambient_noise": 2},
            "n_mels": 128,
            "n_train": N, "n_val": M, "n_test": K,
        }
    """
    db = ParrotDB(db_path)

    # Collect all labeled segments: join segments + latest label per segment
    # We query segments that have at least one label, taking the most recent label.
    conn = db._conn
    rows = conn.execute("""
        SELECT s.id, s.file_path, s.duration_ms,
               l.classification, l.confidence, l.source
        FROM segments s
        INNER JOIN labels l ON l.segment_id = s.id
        WHERE l.id = (
            SELECT l2.id FROM labels l2
            WHERE l2.segment_id = s.id
            ORDER BY l2.created_at DESC
            LIMIT 1
        )
        ORDER BY l.classification
    """).fetchall()

    if not rows:
        print("ERROR: No labeled segments found in database.")
        return {}

    # Build items list
    items = []
    skipped = 0
    for row in rows:
        file_path = row["file_path"]
        classification = row["classification"]
        confidence = row["confidence"]

        # Verify WAV file exists
        if not os.path.isfile(file_path):
            print(f"  WARNING: WAV file not found: {file_path}")
            skipped += 1
            continue

        # Quick shape probe to record feature dimensions in manifest
        try:
            probe = extract_log_mel(file_path)
            feature_shape = list(probe.shape)
        except Exception as e:
            print(f"  WARNING: Could not probe features for {file_path}: {e}")
            skipped += 1
            continue

        items.append({
            "wav_path": os.path.abspath(file_path),
            "label": classification,
            "confidence": confidence,
            "source": row["source"],
            "duration_ms": row["duration_ms"],
            "feature_shape": feature_shape,
        })

    if skipped:
        print(f"  Skipped {skipped} segments (missing files or extraction errors).")

    if not items:
        print("ERROR: No valid segments remain after filtering.")
        return {}

    # Collect unique classes and build label map
    classes = sorted(set(item["label"] for item in items))
    label_map = {cls_name: idx for idx, cls_name in enumerate(classes)}

    # Attach integer label IDs
    for item in items:
        item["label_id"] = label_map[item["label"]]

    # Stratified split
    train_items, val_items, test_items = _stratified_split(
        items, test_split=test_split, val_split=val_split
    )

    # Normalize feature shapes: use the most common shape as the target
    # (segments may have slightly different durations)
    manifest = {
        "train": [
            {
                "wav_path": it["wav_path"],
                "label": it["label"],
                "label_id": it["label_id"],
                "feature_shape": it["feature_shape"],
                "confidence": it["confidence"],
                "source": it["source"],
            }
            for it in train_items
        ],
        "val": [
            {
                "wav_path": it["wav_path"],
                "label": it["label"],
                "label_id": it["label_id"],
                "feature_shape": it["feature_shape"],
                "confidence": it["confidence"],
                "source": it["source"],
            }
            for it in val_items
        ],
        "test": [
            {
                "wav_path": it["wav_path"],
                "label": it["label"],
                "label_id": it["label_id"],
                "feature_shape": it["feature_shape"],
                "confidence": it["confidence"],
                "source": it["source"],
            }
            for it in test_items
        ],
        "classes": classes,
        "label_map": label_map,
        "n_mels": 128,
        "n_train": len(train_items),
        "n_val": len(val_items),
        "n_test": len(test_items),
    }

    # Write manifest
    os.makedirs(output_dir, exist_ok=True)
    manifest_path = os.path.join(output_dir, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    # Write label map separately for convenience
    label_map_path = os.path.join(output_dir, "label_map.json")
    with open(label_map_path, "w", encoding="utf-8") as f:
        json.dump(label_map, f, indent=2)

    print(f"Dataset prepared:")
    print(f"  Classes: {classes}")
    print(f"  Train: {len(train_items)}, Val: {len(val_items)}, Test: {len(test_items)}")
    print(f"  Manifest: {manifest_path}")
    print(f"  Label map: {label_map_path}")

    return manifest


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Prepare training dataset from ParrotDB."
    )
    parser.add_argument("db_path", help="Path to SQLite database")
    parser.add_argument("-o", "--output-dir", default="dataset", help="Output directory for manifest")
    parser.add_argument("--test-split", type=float, default=0.1, help="Test split ratio")
    parser.add_argument("--val-split", type=float, default=0.1, help="Validation split ratio")
    args = parser.parse_args()

    prepare_dataset(
        args.db_path,
        args.output_dir,
        test_split=args.test_split,
        val_split=args.val_split,
    )
