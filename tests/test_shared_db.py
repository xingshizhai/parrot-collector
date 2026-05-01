# tests/test_shared_db.py
import tempfile, os
from datetime import datetime, timezone
from shared.db import get_session_factory, Device, RecordingSession, Job, Segment, MLModel

def make_factory():
    tmp = tempfile.mktemp(suffix=".db")
    return get_session_factory(tmp), tmp

def test_create_device():
    factory, _ = make_factory()
    with factory() as s:
        s.add(Device(id="rk1", name="RK3568 #1", type="rk3568"))
        s.commit()
        d = s.get(Device, "rk1")
    assert d.name == "RK3568 #1"

def test_create_session():
    factory, _ = make_factory()
    with factory() as s:
        s.add(RecordingSession(session_id="s1", start_time="2026-05-01T00:00:00Z",
                               video_frames=100, audio_frames=400,
                               process_status="pending"))
        s.commit()
        sess = s.get(RecordingSession, "s1")
    assert sess.process_status == "pending"

def test_create_job():
    factory, _ = make_factory()
    with factory() as s:
        s.add(Job(job_id="j1", type="analyze", service="processor", status="queued"))
        s.commit()
        job = s.get(Job, "j1")
    assert job.status == "queued"
    assert job.progress == 0

def test_alter_table_idempotent():
    """init_db 可以重复调用，不报错。"""
    factory, tmp = make_factory()
    factory2 = get_session_factory(tmp)  # 第二次初始化同一路径
    # 不抛出异常即通过
