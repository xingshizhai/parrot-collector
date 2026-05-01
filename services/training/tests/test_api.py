import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

_tmp_db = tempfile.mktemp(suffix=".db")
os.environ["DB_PATH"]    = _tmp_db
os.environ["MODELS_DIR"] = "/tmp/test-models"

from fastapi.testclient import TestClient
import services.training.main as m

client = TestClient(m.app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["service"] == "training"


def test_gpu_status_returns_dict():
    r = client.get("/gpu/status")
    assert r.status_code == 200
    assert "gpus" in r.json()   # 可能为空列表（无 GPU 时）


def test_train_missing_dataset_id():
    r = client.post("/jobs/train", json={"model_type": "cnn"})
    assert r.status_code == 400


def test_models_empty():
    r = client.get("/models")
    assert r.status_code == 200
    assert r.json()["models"] == []
