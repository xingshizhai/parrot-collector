# services/training/dataset.py
"""从 NFS 挂载的录制目录准备训练数据集。"""

import logging
import os
from typing import Callable, Optional

import numpy as np

logger = logging.getLogger(__name__)

RECORDINGS_DIR = os.environ.get("RECORDINGS_DIR", "/mnt/parrot-recordings")
N_MFCC        = 13
SAMPLE_RATE   = 32000
DURATION_S    = 3.0


def list_datasets() -> list[dict]:
    """列出有标注片段的 session（可作为训练数据集）。"""
    from shared.db import get_session_factory, Segment, RecordingSession
    db_path = os.environ.get("DB_PATH", "/mnt/parrot-recordings/parrot.db")
    factory = get_session_factory(db_path)
    with factory() as s:
        sessions = (s.query(RecordingSession.session_id)
                     .join(Segment, RecordingSession.session_id == Segment.session_id)
                     .filter(Segment.label.isnot(None))
                     .distinct().all())
        result = []
        for (sid,) in sessions:
            count = (s.query(Segment)
                      .filter(Segment.session_id == sid, Segment.label.isnot(None))
                      .count())
            result.append({"dataset_id": sid, "session_id": sid,
                           "labeled_segments": count})
    return result


def prepare_dataset(dataset_id: str,
                    progress_cb: Optional[Callable] = None):
    """返回 (X, y, labels)：MFCC 特征矩阵、类别索引、类别名称列表。"""
    import librosa
    from shared.db import get_session_factory, Segment
    db_path = os.environ.get("DB_PATH", "/mnt/parrot-recordings/parrot.db")
    factory = get_session_factory(db_path)

    with factory() as s:
        segs = (s.query(Segment)
                 .filter(Segment.session_id == dataset_id,
                         Segment.label.isnot(None))
                 .all())

    label_set = sorted({seg.label for seg in segs})
    label2idx = {l: i for i, l in enumerate(label_set)}

    X, y = [], []
    target_len = int(SAMPLE_RATE * DURATION_S)
    for i, seg in enumerate(segs):
        if not seg.file_wav or not os.path.exists(seg.file_wav):
            continue
        try:
            audio, sr = librosa.load(seg.file_wav, sr=SAMPLE_RATE,
                                     mono=True, duration=DURATION_S)
            if len(audio) < target_len:
                audio = np.pad(audio, (0, target_len - len(audio)))
            else:
                audio = audio[:target_len]
            mfcc = librosa.feature.mfcc(y=audio, sr=sr, n_mfcc=N_MFCC)
            X.append(mfcc)
            y.append(label2idx[seg.label])
        except Exception as e:
            logger.warning("Skip segment %s: %s", seg.segment_id, e)
        if progress_cb and i % 20 == 0:
            progress_cb(int(i / len(segs) * 50), "preparing_dataset")

    return np.array(X), np.array(y), label_set
