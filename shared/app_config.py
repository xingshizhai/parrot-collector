# shared/app_config.py
"""统一配置模块，所有 PC 服务共用。从 parrot.config.json 读取，不使用环境变量。"""
import dataclasses
import json
from pathlib import Path

CONFIG_PATH = Path(__file__).parent.parent / "parrot.config.json"


@dataclasses.dataclass
class AppConfig:
    data_dir:      str = "./recordings"
    collector_url: str = "http://localhost:8100"
    processor_url: str = "http://localhost:8101"
    training_url:  str = "http://192.168.1.88:8200"
    llm_url:       str = "http://192.168.1.88:8201"

    @property
    def db_path(self) -> str:
        return str(Path(self.data_dir) / "parrot.db")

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
    CONFIG_PATH.write_text(
        json.dumps(dataclasses.asdict(cfg), indent=2, ensure_ascii=False))


config = load_config()
