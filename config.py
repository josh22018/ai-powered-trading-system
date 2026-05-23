"""
Central config loader for Kairos X.
Reads config.json from the project root; falls back to safe defaults.
"""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any

_PATH  = Path(__file__).resolve().parent / 'config.json'
_cache: dict | None = None


def _load() -> dict:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(_PATH.read_text())
        except Exception:
            _cache = {}
    return _cache


def get(section: str, key: str, default: Any = None) -> Any:
    return _load().get(section, {}).get(key, default)
