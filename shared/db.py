# shared/db.py
"""SQLAlchemy 2.0 模型，供所有 Python 服务共用。"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import (
    Boolean, Column, DateTime, Float, Integer,
    String, Text, create_engine, event, text
)
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


class Device(Base):
    __tablename__ = "devices"
    id          = Column(String, primary_key=True)
    name        = Column(String, nullable=False)
    type        = Column(String, nullable=False)   # rk3568 | esp32
    last_seen   = Column(DateTime)
    config_json = Column(Text)                     # JSON 快照


class RecordingSession(Base):
    __tablename__ = "sessions"
    session_id     = Column(String, primary_key=True)
    device_id      = Column(String)
    start_time     = Column(String)   # ISO8601 格式字符串，如 "2026-05-01T00:00:00+00:00"
    end_time       = Column(String)   # ISO8601 格式字符串
    duration_ms    = Column(Integer)
    video_frames   = Column(Integer, default=0)
    audio_frames   = Column(Integer, default=0)
    video_dropped_frames = Column(Integer, default=0)
    audio_dropped_frames = Column(Integer, default=0)
    resolution     = Column(String)
    audio_format   = Column(String)
    file_mp4       = Column(String)
    file_wav       = Column(String)
    process_status = Column(String, default="pending")
    # process_status: pending | processing | done | failed


class Segment(Base):
    __tablename__ = "segments"
    segment_id       = Column(String, primary_key=True)
    session_id       = Column(String, nullable=False)
    start_ms         = Column(Integer, nullable=False)
    end_ms           = Column(Integer, nullable=False)
    duration_ms      = Column(Integer, nullable=False)
    file_wav         = Column(String)
    features_json    = Column(Text)
    label            = Column(String)
    label_source     = Column(String)     # human | llm | rule | model
    label_confidence = Column(Float)
    llm_transcript   = Column(Text)
    reviewed         = Column(Boolean, default=False)


class Job(Base):
    __tablename__ = "jobs"
    job_id      = Column(String, primary_key=True)
    type        = Column(String, nullable=False)   # analyze | segment | label | train
    service     = Column(String, nullable=False)   # processor | llm | training
    status      = Column(String, nullable=False, default="queued")
    progress    = Column(Integer, default=0)
    params_json = Column(Text)
    result_json = Column(Text)
    error       = Column(Text)
    created_at  = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    finished_at = Column(DateTime)


class MLModel(Base):
    __tablename__ = "models"
    model_id     = Column(String, primary_key=True)
    name         = Column(String, nullable=False)
    type         = Column(String, nullable=False)   # cnn | tinyml
    job_id       = Column(String)
    accuracy     = Column(Float)
    val_loss     = Column(Float)
    dataset_size = Column(Integer)
    labels_json  = Column(Text)
    file_tflite  = Column(String)
    file_onnx    = Column(String)
    created_at   = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    notes        = Column(Text)


def make_engine(db_path: str):
    url = f"sqlite:///{db_path}"
    engine = create_engine(
        url,
        connect_args={"check_same_thread": False, "timeout": 10},
    )
    # WAL 模式，多进程并发读；忽略并发启动时的 "database is locked"
    @event.listens_for(engine, "connect")
    def set_wal(conn, _):
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
        except Exception:
            pass
    return engine


def init_db(engine):
    """建表（已有表不覆盖）+ 执行 ALTER TABLE 补列。重试以应对并发启动时的锁竞争。"""
    import time
    for attempt in range(5):
        try:
            Base.metadata.create_all(engine, checkfirst=True)
            break
        except OperationalError as e:
            if "locked" in str(e) and attempt < 4:
                time.sleep(1 + attempt)
            else:
                raise
    with engine.connect() as conn:
        # 兼容旧 sessions 表（字段可能缺失）
        for col, ddl in [
            ("device_id",      "TEXT"),
            ("file_mp4",       "TEXT"),
            ("file_wav",       "TEXT"),
            ("process_status", "TEXT DEFAULT 'pending'"),
        ]:
            try:
                conn.execute(text(f"ALTER TABLE sessions ADD COLUMN {col} {ddl}"))
                conn.commit()
            except OperationalError:
                pass  # 列已存在
        # 兼容旧 segments 表
        for col, ddl in [
            ("label_source",     "TEXT"),
            ("label_confidence", "REAL"),
            ("llm_transcript",   "TEXT"),
            ("reviewed",         "INTEGER DEFAULT 0"),
        ]:
            try:
                conn.execute(text(f"ALTER TABLE segments ADD COLUMN {col} {ddl}"))
                conn.commit()
            except Exception:
                pass


def get_session_factory(db_path: str):
    engine = make_engine(db_path)
    init_db(engine)
    return sessionmaker(engine, expire_on_commit=False)
