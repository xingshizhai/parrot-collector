"""Unit tests for the ParrotDB SQLite database module."""

import unittest
import os
import sys
import tempfile
import sqlite3

# Add project root to path so tools package is importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tools.common.db import ParrotDB, Session, Segment, Label, Model


class TestParrotDB(unittest.TestCase):
    """Tests for ParrotDB using an in-memory database."""

    def setUp(self):
        self.db = ParrotDB(db_path=":memory:")

    # --- Session tests ---
    def test_create_session(self):
        session = self.db.create_session(
            session_id="sess-001",
            start_time="2026-04-30T10:00:00Z",
            resolution="1920x1080",
            audio_format="opus",
        )
        self.assertIsInstance(session, Session)
        self.assertEqual(session.session_id, "sess-001")
        self.assertEqual(session.start_time, "2026-04-30T10:00:00Z")
        self.assertEqual(session.resolution, "1920x1080")
        self.assertEqual(session.audio_format, "opus")
        self.assertEqual(session.video_frames, 0)
        self.assertEqual(session.audio_frames, 0)
        self.assertIsNotNone(session.id)

    def test_get_session(self):
        self.db.create_session(
            session_id="sess-002",
            start_time="2026-04-30T11:00:00Z",
        )
        session = self.db.get_session("sess-002")
        self.assertIsNotNone(session)
        self.assertEqual(session.session_id, "sess-002")

    def test_get_session_not_found(self):
        session = self.db.get_session("nonexistent")
        self.assertIsNone(session)

    def test_update_session(self):
        self.db.create_session(
            session_id="sess-003",
            start_time="2026-04-30T12:00:00Z",
        )
        result = self.db.update_session(
            "sess-003",
            end_time="2026-04-30T13:00:00Z",
            duration_ms=3600000,
            video_frames=1000,
            audio_frames=500,
        )
        self.assertTrue(result)
        session = self.db.get_session("sess-003")
        self.assertEqual(session.end_time, "2026-04-30T13:00:00Z")
        self.assertEqual(session.duration_ms, 3600000)
        self.assertEqual(session.video_frames, 1000)
        self.assertEqual(session.audio_frames, 500)

    def test_update_session_no_kwargs(self):
        result = self.db.update_session("sess-003")
        self.assertFalse(result)

    def test_list_sessions(self):
        self.db.create_session("sess-a", "2026-04-30T10:00:00Z")
        self.db.create_session("sess-b", "2026-04-30T09:00:00Z")
        self.db.create_session("sess-c", "2026-04-30T11:00:00Z")
        sessions = self.db.list_sessions(limit=10)
        self.assertEqual(len(sessions), 3)
        # Ordered by start_time DESC
        self.assertEqual(sessions[0].session_id, "sess-c")
        self.assertEqual(sessions[1].session_id, "sess-a")
        self.assertEqual(sessions[2].session_id, "sess-b")

    # --- Segment tests ---
    def test_create_segment(self):
        self.db.create_session("sess-010", "2026-04-30T10:00:00Z")
        segment = self.db.create_segment(
            file_path="/data/seg001.wav",
            session_id="sess-010",
            start_time_ms=1000,
            duration_ms=5000,
        )
        self.assertIsInstance(segment, Segment)
        self.assertEqual(segment.file_path, "/data/seg001.wav")
        self.assertEqual(segment.session_id, "sess-010")
        self.assertEqual(segment.start_time_ms, 1000)
        self.assertEqual(segment.duration_ms, 5000)
        self.assertIsNotNone(segment.id)

    def test_get_segment(self):
        self.db.create_session("sess-011", "2026-04-30T10:00:00Z")
        seg = self.db.create_segment("/data/seg002.wav", "sess-011", 2000, 3000)
        fetched = self.db.get_segment(seg.id)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.file_path, "/data/seg002.wav")

    def test_get_segment_not_found(self):
        segment = self.db.get_segment(99999)
        self.assertIsNone(segment)

    def test_list_segments_with_session_filter(self):
        self.db.create_session("sess-020", "2026-04-30T10:00:00Z")
        self.db.create_session("sess-021", "2026-04-30T11:00:00Z")
        self.db.create_segment("/data/a.wav", "sess-020", 100, 200)
        self.db.create_segment("/data/b.wav", "sess-020", 300, 400)
        self.db.create_segment("/data/c.wav", "sess-021", 500, 600)

        segments = self.db.list_segments(session_id="sess-020", limit=100)
        self.assertEqual(len(segments), 2)
        self.assertEqual(segments[0].file_path, "/data/a.wav")
        self.assertEqual(segments[1].file_path, "/data/b.wav")

    def test_list_segments_no_filter(self):
        self.db.create_session("sess-030", "2026-04-30T10:00:00Z")
        self.db.create_segment("/data/x.wav", "sess-030", 100, 200)
        self.db.create_segment("/data/y.wav", "sess-030", 300, 400)
        segments = self.db.list_segments(limit=100)
        self.assertEqual(len(segments), 2)

    # --- Label tests ---
    def test_create_label(self):
        self.db.create_session("sess-040", "2026-04-30T10:00:00Z")
        seg = self.db.create_segment("/data/seg003.wav", "sess-040", 0, 1000)
        label = self.db.create_label(
            segment_id=seg.id,
            classification="parrot_call",
            confidence=0.95,
            source="ml",
        )
        self.assertIsInstance(label, Label)
        self.assertEqual(label.segment_id, seg.id)
        self.assertEqual(label.classification, "parrot_call")
        self.assertEqual(label.confidence, 0.95)
        self.assertEqual(label.source, "ml")

    def test_get_label(self):
        self.db.create_session("sess-041", "2026-04-30T10:00:00Z")
        seg = self.db.create_segment("/data/seg004.wav", "sess-041", 0, 1000)
        lbl = self.db.create_label(seg.id, "human_voice", 0.80, "llm")
        fetched = self.db.get_label(lbl.id)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.classification, "human_voice")

    def test_get_label_not_found(self):
        label = self.db.get_label(99999)
        self.assertIsNone(label)

    # --- Model tests ---
    def test_create_model(self):
        model = self.db.create_model(
            model_type="small",
            model_path="/models/v1.tflite",
            accuracy=0.92,
            recall=0.89,
            precision=0.94,
            train_date="2026-04-30T10:00:00Z",
            notes="First model",
        )
        self.assertIsInstance(model, Model)
        self.assertEqual(model.model_type, "small")
        self.assertEqual(model.model_path, "/models/v1.tflite")
        self.assertEqual(model.accuracy, 0.92)
        self.assertEqual(model.notes, "First model")

    def test_get_model(self):
        m = self.db.create_model(
            "large", "/models/v2.pth", 0.95, 0.93, 0.96,
            "2026-04-30T12:00:00Z",
        )
        fetched = self.db.get_model(m.id)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.model_type, "large")

    def test_get_model_not_found(self):
        model = self.db.get_model(99999)
        self.assertIsNone(model)

    def test_list_models(self):
        self.db.create_model("small", "/models/a.tflite", 0.90, 0.88, 0.91, "2026-04-29T10:00:00Z")
        self.db.create_model("large", "/models/b.pth", 0.95, 0.93, 0.96, "2026-04-30T10:00:00Z")
        models = self.db.list_models()
        self.assertEqual(len(models), 2)
        # Ordered by train_date DESC
        self.assertEqual(models[0].model_type, "large")
        self.assertEqual(models[1].model_type, "small")

    # --- Foreign key enforcement ---
    def test_foreign_key_segment_requires_valid_session(self):
        """Foreign keys should be enforced: segment must reference existing session."""
        # This should raise an IntegrityError since the session doesn't exist
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.create_segment("/data/orphan.wav", "nonexistent-session", 0, 1000)

    # --- WAL journal mode ---
    def test_wal_journal_mode(self):
        """WAL journal mode should be enabled for file-based databases."""
        # In-memory databases always report 'memory' regardless of WAL pragma,
        # so use a temp file to verify WAL mode is actually set.
        tmp_path = os.path.join(tempfile.gettempdir(), "test_parrot_wal.db")
        db = ParrotDB(db_path=tmp_path)
        try:
            row = db._conn.execute("PRAGMA journal_mode").fetchone()
            self.assertEqual(row[0], "wal")
        finally:
            db._conn.close()
            for ext in ["", "-wal", "-shm"]:
                try:
                    os.unlink(tmp_path + ext)
                except OSError:
                    pass


if __name__ == "__main__":
    unittest.main()
