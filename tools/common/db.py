"""SQLite database for parrot collector analysis and training data."""

import sqlite3
import json
import os
from datetime import datetime, timezone
from contextlib import contextmanager
from typing import Optional
from dataclasses import dataclass, asdict


@dataclass
class Segment:
    id: Optional[int]
    file_path: str
    session_id: str
    start_time_ms: int
    duration_ms: int
    created_at: str

@dataclass
class Label:
    id: Optional[int]
    segment_id: int
    classification: str  # "parrot_call", "human_voice", "ambient_noise"
    confidence: float
    source: str  # "rule", "ml", "llm", "manual"
    created_at: str

@dataclass
class Session:
    id: Optional[int]
    session_id: str
    start_time: str
    end_time: Optional[str]
    duration_ms: Optional[int]
    video_frames: int
    audio_frames: int
    video_dropped_frames: int
    audio_dropped_frames: int
    resolution: str
    audio_format: str

@dataclass
class Model:
    id: Optional[int]
    model_type: str  # "small" (ESP32) or "large" (PC)
    model_path: str
    accuracy: float
    recall: float
    precision: float
    train_date: str
    notes: str = ""


class ParrotDB:
    """Lightweight SQLite database for parrot collector data."""

    def __init__(self, db_path: str = "parrot.db"):
        self.db_path = db_path
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._init_db()

    def _init_db(self):
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT UNIQUE NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT,
                duration_ms INTEGER,
                video_frames INTEGER DEFAULT 0,
                audio_frames INTEGER DEFAULT 0,
                video_dropped_frames INTEGER DEFAULT 0,
                audio_dropped_frames INTEGER DEFAULT 0,
                resolution TEXT,
                audio_format TEXT
            );

            CREATE TABLE IF NOT EXISTS segments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_path TEXT NOT NULL,
                session_id TEXT NOT NULL,
                start_time_ms INTEGER NOT NULL,
                duration_ms INTEGER NOT NULL,
                created_at TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (session_id) REFERENCES sessions(session_id)
            );

            CREATE TABLE IF NOT EXISTS labels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                segment_id INTEGER NOT NULL,
                classification TEXT NOT NULL,
                confidence REAL NOT NULL,
                source TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (segment_id) REFERENCES segments(id)
            );

            CREATE TABLE IF NOT EXISTS models (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                model_type TEXT NOT NULL,
                model_path TEXT NOT NULL,
                accuracy REAL,
                recall REAL,
                precision REAL,
                train_date TEXT NOT NULL,
                notes TEXT DEFAULT ''
            );
        """)
        self._conn.commit()

    @contextmanager
    def _connect(self):
        try:
            yield self._conn
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    # --- Session CRUD ---
    def create_session(self, session_id: str, start_time: str,
                       resolution: str = "", audio_format: str = "") -> Session:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions (session_id, start_time, resolution, audio_format) VALUES (?, ?, ?, ?)",
                (session_id, start_time, resolution, audio_format),
            )
            return self.get_session(session_id)

    def get_session(self, session_id: str) -> Optional[Session]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            return Session(**dict(row)) if row else None

    def update_session(self, session_id: str, **kwargs) -> bool:
        if not kwargs:
            return False
        fields = ", ".join(f"{k} = ?" for k in kwargs)
        values = list(kwargs.values()) + [session_id]
        with self._connect() as conn:
            cursor = conn.execute(f"UPDATE sessions SET {fields} WHERE session_id = ?", values)
            return cursor.rowcount > 0

    def list_sessions(self, limit: int = 50) -> list[Session]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM sessions ORDER BY start_time DESC LIMIT ?", (limit,)).fetchall()
            return [Session(**dict(r)) for r in rows]

    # --- Segment CRUD ---
    def create_segment(self, file_path: str, session_id: str,
                       start_time_ms: int, duration_ms: int) -> Segment:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO segments (file_path, session_id, start_time_ms, duration_ms) VALUES (?, ?, ?, ?)",
                (file_path, session_id, start_time_ms, duration_ms),
            )
            return self.get_segment(cursor.lastrowid)

    def get_segment(self, segment_id: int) -> Optional[Segment]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM segments WHERE id = ?", (segment_id,)).fetchone()
            return Segment(**dict(row)) if row else None

    def list_segments(self, session_id: Optional[str] = None, limit: int = 100) -> list[Segment]:
        with self._connect() as conn:
            if session_id:
                rows = conn.execute(
                    "SELECT * FROM segments WHERE session_id = ? ORDER BY start_time_ms LIMIT ?",
                    (session_id, limit),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM segments ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
            return [Segment(**dict(r)) for r in rows]

    # --- Label CRUD ---
    def create_label(self, segment_id: int, classification: str,
                     confidence: float, source: str) -> Label:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO labels (segment_id, classification, confidence, source) VALUES (?, ?, ?, ?)",
                (segment_id, classification, confidence, source),
            )
            return self.get_label(cursor.lastrowid)

    def get_label(self, label_id: int) -> Optional[Label]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM labels WHERE id = ?", (label_id,)).fetchone()
            return Label(**dict(row)) if row else None

    def get_labels_for_segment(self, segment_id: int) -> list[Label]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM labels WHERE segment_id = ? ORDER BY created_at DESC",
                (segment_id,),
            ).fetchall()
            return [Label(**dict(r)) for r in rows]

    # --- Model CRUD ---
    def create_model(self, model_type: str, model_path: str,
                     accuracy: float, recall: float, precision: float,
                     train_date: str, notes: str = "") -> Model:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO models (model_type, model_path, accuracy, recall, precision, train_date, notes) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (model_type, model_path, accuracy, recall, precision, train_date, notes),
            )
            return self.get_model(cursor.lastrowid)

    def get_model(self, model_id: int) -> Optional[Model]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM models WHERE id = ?", (model_id,)).fetchone()
            return Model(**dict(row)) if row else None

    def list_models(self) -> list[Model]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM models ORDER BY train_date DESC").fetchall()
            return [Model(**dict(r)) for r in rows]
