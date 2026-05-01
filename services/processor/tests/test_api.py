import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

_tmp_db = tempfile.mktemp(suffix=".db")
os.environ["DB_PATH"] = _tmp_db

from fastapi.testclient import TestClient
import services.processor.main as m

client = TestClient(m.app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["service"] == "processor"


def test_jobs_empty():
    r = client.get("/jobs")
    assert r.status_code == 200
    assert r.json()["jobs"] == []


def test_segments_empty():
    r = client.get("/segments")
    assert r.status_code == 200
    assert r.json()["segments"] == []


def test_analyze_missing_session():
    r = client.post("/jobs/analyze", json={"session_id": "nonexistent"})
    assert r.status_code == 404
