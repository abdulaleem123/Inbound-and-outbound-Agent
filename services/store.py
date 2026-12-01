"""Simple JSON persistence for orders, reservations, meetings — for the frontend."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict, List

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
_lock = threading.Lock()


def _path(name: str) -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    p = DATA_DIR / f"{name}.json"
    if not p.exists():
        p.write_text("[]", encoding="utf-8")
    return p


def load_all(name: str) -> List[Dict[str, Any]]:
    with _lock:
        try:
            return json.loads(_path(name).read_text(encoding="utf-8"))
        except Exception:
            return []


def append(name: str, item: Dict[str, Any]) -> Dict[str, Any]:
    with _lock:
        items = []
        p = _path(name)
        try:
            items = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            items = []
        items.insert(0, item)
        p.write_text(json.dumps(items, indent=2), encoding="utf-8")
        return item
