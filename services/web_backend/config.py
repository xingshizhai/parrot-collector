# services/web_backend/config.py
import dataclasses
import json
import os


@dataclasses.dataclass
class ServiceConfig:
    collector_url: str = "http://localhost:8100"
    processor_url: str = "http://localhost:8101"
    training_url:  str = "http://192.168.1.88:8200"
    llm_url:       str = "http://192.168.1.88:8201"
    db_path:       str = "recordings/parrot.db"
    output_dir:    str = "recordings"


CONFIG_FILE = os.environ.get("CONFIG_FILE", "services/web_backend/config.json")


def load_config() -> ServiceConfig:
    cfg = ServiceConfig()
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE) as f:
            data = json.load(f)
        for k, v in data.items():
            if hasattr(cfg, k):
                setattr(cfg, k, v)
    for k in dataclasses.fields(cfg):
        env_val = os.environ.get(k.name.upper())
        if env_val:
            setattr(cfg, k.name, env_val)
    return cfg


def save_config(cfg: ServiceConfig):
    os.makedirs(os.path.dirname(CONFIG_FILE) or ".", exist_ok=True)
    with open(CONFIG_FILE, "w") as f:
        json.dump(dataclasses.asdict(cfg), f, indent=2)


config = load_config()
