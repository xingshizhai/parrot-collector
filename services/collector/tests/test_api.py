import importlib
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

import pytest
from fastapi.testclient import TestClient

# 用临时目录 + PARROT_CONFIG 隔离测试 DB（shared.app_config 不读 DB_PATH 环境变量）
_tmp_dir = tempfile.mkdtemp()
_tmp_cfg = os.path.join(_tmp_dir, "parrot.config.json")
with open(_tmp_cfg, "w") as _f:
    json.dump({"data_dir": _tmp_dir}, _f)
os.environ["PARROT_CONFIG"] = _tmp_cfg
os.environ["PARROT_DB"] = os.path.join(_tmp_dir, "test.db")


def make_client():
    import shared.app_config as _ac
    importlib.reload(_ac)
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
