import os
from pathlib import Path

import yaml
from dotenv import load_dotenv


def merge(base, override):
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge(base[key], value)
        else:
            base[key] = value
    return base


def load_config():
    root = Path(__file__).parent
    config = yaml.safe_load((root / "settings.yml").read_text(encoding="utf-8"))
    overlay = os.environ.get("IZB_SETTINGS_OVERLAY")
    if overlay and Path(overlay).is_file():
        merge(config, yaml.safe_load(Path(overlay).read_text(encoding="utf-8")) or {})
    if config.get("load_dotenv"):
        load_dotenv(root / ".env")
    return config
