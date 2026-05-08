# shared/app_config.py
"""统一配置模块，所有 PC 服务共用。从 parrot.config.json 读取，不使用环境变量。"""
import dataclasses
import json
import os
from pathlib import Path


def _default_config_path() -> Path:
    env = os.environ.get("PARROT_CONFIG")
    if env:
        return Path(env)
    return Path(__file__).parent.parent / "parrot.config.json"


CONFIG_PATH = _default_config_path()


@dataclasses.dataclass
class AppConfig:
    data_dir:            str   = "./recordings"
    collector_url:       str   = "http://localhost:8100"
    processor_url:       str   = "http://localhost:8101"
    training_url:        str   = "http://192.168.1.88:8200"
    llm_url:             str   = "http://192.168.1.88:8201"
    preview_interval_s:  float = 2.0

    @property
    def db_path(self) -> str:
        # PARROT_DB overrides the path (used by tests to get an isolated DB)
        env_db = os.environ.get("PARROT_DB")
        if env_db:
            Path(env_db).parent.mkdir(parents=True, exist_ok=True)
            return env_db
        # SQLite does not work over CIFS/NFS — always use local storage
        local_dir = Path.home() / ".local" / "share" / "parrot"
        local_dir.mkdir(parents=True, exist_ok=True)
        return str(local_dir / "parrot.db")

    @property
    def models_dir(self) -> str:
        return str(Path(self.data_dir).parent / "models")


def load_config() -> AppConfig:
    cfg = AppConfig()
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text())
            for k, v in data.items():
                if hasattr(cfg, k):
                    setattr(cfg, k, v)
        except (json.JSONDecodeError, OSError):
            pass
    return cfg


def save_config(cfg: AppConfig):
    text = json.dumps(dataclasses.asdict(cfg), indent=2, ensure_ascii=False)
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, CONFIG_PATH)


config = load_config()
