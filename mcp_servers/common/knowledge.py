"""Curated YAML knowledge files in data/ (season rules, fares, place aliases)."""

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


@lru_cache
def load_yaml(name: str) -> dict[str, Any]:
    return yaml.safe_load((DATA_DIR / name).read_text())
