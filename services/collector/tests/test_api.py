import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

import pytest
from fastapi.testclient import TestClient

_tmp_db = tempfile.mktemp(suffix=".db")
os.environ["DB_PATH"] = _tmp_db


def make_client():
    import importlib
    import services.collector.main as m
    importlib.reload(m)
    return TestClient(m.app)


def test_health():
    client = make_client()
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert r.json()["service"] == "collector"


def test_status_disconnected():
    client = make_client()
    r = client.get("/status")
    assert r.status_code == 200
    assert r.json()["connected"] is False


def test_control_no_device():
    client = make_client()
    r = client.post("/control", json={"cmd": "start_capture"})
    assert r.status_code == 503


def test_sessions_empty():
    client = make_client()
    r = client.get("/sessions")
    assert r.status_code == 200
    assert r.json()["sessions"] == []
