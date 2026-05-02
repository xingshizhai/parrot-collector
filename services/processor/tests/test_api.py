import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

# 用临时目录 + PARROT_CONFIG 隔离测试 DB（shared.app_config 不读 DB_PATH 环境变量）
_tmp_dir = tempfile.mkdtemp()
_tmp_cfg = os.path.join(_tmp_dir, "parrot.config.json")
with open(_tmp_cfg, "w") as _f:
    json.dump({"data_dir": _tmp_dir}, _f)
os.environ["PARROT_CONFIG"] = _tmp_cfg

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
