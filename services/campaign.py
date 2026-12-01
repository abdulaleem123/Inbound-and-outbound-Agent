"""
Outbound campaign control: start / pause / resume / stop.

manual mode  → humans still approve each lead; Start only marks campaign running.
auto mode    → while running, API worker dials next eligible queue lead.
Pause stops new dials; Resume continues; Stop ends the campaign.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
_FILE = DATA_DIR / "campaign.json"
_lock = threading.Lock()

DEFAULT = {
    "status": "stopped",  # stopped | running | paused
    "dial_mode": "manual",  # manual | auto
    "started_at": None,
    "paused_at": None,
    "stopped_at": None,
    "calls_started": 0,
    "last_lead_id": "",
    "last_error": "",
    "updated_at": None,
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_campaign() -> Dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with _lock:
        if not _FILE.exists():
            data = dict(DEFAULT)
            _FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
            return data
        try:
            data = json.loads(_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = dict(DEFAULT)
        out = dict(DEFAULT)
        out.update(data or {})
        return out


def _save(data: Dict[str, Any]) -> Dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = _now()
    with _lock:
        _FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


def start(*, dial_mode: Optional[str] = None) -> Dict[str, Any]:
    from services import crm

    cur = get_campaign()
    mode = dial_mode or cur.get("dial_mode") or crm.get_settings().get("campaign_dial_mode") or "manual"
    if mode not in ("manual", "auto"):
        mode = "manual"
    cur["status"] = "running"
    cur["dial_mode"] = mode
    cur["started_at"] = _now()
    cur["paused_at"] = None
    cur["stopped_at"] = None
    cur["last_error"] = ""
    crm.update_settings({"campaign_dial_mode": mode})
    return _save(cur)


def pause() -> Dict[str, Any]:
    cur = get_campaign()
    if cur.get("status") != "running":
        cur["last_error"] = "Campaign is not running"
        return _save(cur)
    cur["status"] = "paused"
    cur["paused_at"] = _now()
    cur["last_error"] = ""
    return _save(cur)


def resume() -> Dict[str, Any]:
    cur = get_campaign()
    if cur.get("status") != "paused":
        cur["last_error"] = "Campaign is not paused"
        return _save(cur)
    cur["status"] = "running"
    cur["paused_at"] = None
    cur["last_error"] = ""
    return _save(cur)


def stop() -> Dict[str, Any]:
    cur = get_campaign()
    cur["status"] = "stopped"
    cur["stopped_at"] = _now()
    cur["last_error"] = ""
    return _save(cur)


def can_auto_dial() -> bool:
    cur = get_campaign()
    return cur.get("status") == "running" and cur.get("dial_mode") == "auto"


def mark_dialed(lead_id: str) -> Dict[str, Any]:
    cur = get_campaign()
    cur["calls_started"] = int(cur.get("calls_started") or 0) + 1
    cur["last_lead_id"] = lead_id
    return _save(cur)


def set_error(msg: str) -> Dict[str, Any]:
    cur = get_campaign()
    cur["last_error"] = msg
    return _save(cur)
