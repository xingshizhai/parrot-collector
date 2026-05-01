import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

_tmp_db = tempfile.mktemp(suffix=".db")
os.environ["DB_PATH"]   = _tmp_db
os.environ["OLLAMA_URL"] = "http://localhost:11434"

from fastapi.testclient import TestClient
import services.llm.main as m

client = TestClient(m.app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["service"] == "llm"


def test_models_when_ollama_offline():
    r = client.get("/models")
    assert r.status_code == 200
    assert "models" in r.json()


def test_label_requires_segment_ids():
    r = client.post("/jobs/label", json={"segment_ids": []})
    assert r.status_code == 400
