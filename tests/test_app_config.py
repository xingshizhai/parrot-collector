# tests/test_app_config.py
import json, tempfile
from pathlib import Path


def test_load_defaults(monkeypatch, tmp_path):
    """文件不存在时使用默认值。"""
    import shared.app_config as m
    monkeypatch.setattr(m, "CONFIG_PATH", tmp_path / "missing.json")
    cfg = m.load_config()
    assert cfg.data_dir == "./recordings"
    assert cfg.collector_url == "http://localhost:8100"


def test_load_custom(monkeypatch, tmp_path):
    """从文件读取覆盖默认值。"""
    import shared.app_config as m
    p = tmp_path / "cfg.json"
    p.write_text(json.dumps({"data_dir": "/media/nas"}))
    monkeypatch.setattr(m, "CONFIG_PATH", p)
    cfg = m.load_config()
    assert cfg.data_dir == "/media/nas"
    assert cfg.collector_url == "http://localhost:8100"  # 默认值保留


def test_db_path_property(monkeypatch, tmp_path):
    from shared.app_config import AppConfig
    # default: always local storage (avoid CIFS issues)
    monkeypatch.delenv("PARROT_DB", raising=False)
    cfg = AppConfig(data_dir="/data/parrot")
    assert cfg.db_path.endswith("parrot.db")
    assert "parrot" in cfg.db_path

    # PARROT_DB env override (used in tests)
    override = str(tmp_path / "test.db")
    monkeypatch.setenv("PARROT_DB", override)
    assert cfg.db_path == override


def test_save_config(monkeypatch, tmp_path):
    import shared.app_config as m
    p = tmp_path / "cfg.json"
    monkeypatch.setattr(m, "CONFIG_PATH", p)
    cfg = m.AppConfig(data_dir="/media/nas")
    m.save_config(cfg)
    saved = json.loads(p.read_text())
    assert saved["data_dir"] == "/media/nas"
