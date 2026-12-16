import os
from pathlib import Path

import yaml

BASE = Path(__file__).resolve().parent.parent
CFG: dict = {}


def load(path=None) -> dict:
    p = Path(path or os.environ.get("SV_CONFIG") or BASE / "config.yaml")
    with open(p, encoding="utf-8") as f:
        CFG.clear()
        CFG.update(yaml.safe_load(f) or {})
    return CFG


def path(rel: str) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else BASE / p


def get(*keys, default=None):
    cur = CFG
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur
