from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


@lru_cache
def settings() -> dict:
    return yaml.safe_load((ROOT / "config" / "settings.yaml").read_text())


@lru_cache
def rules_file() -> dict:
    return yaml.safe_load((ROOT / "config" / "rules.yaml").read_text())
