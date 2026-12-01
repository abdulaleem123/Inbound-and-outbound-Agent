"""
Human-in-the-loop call queue.
Excel/CSV leads are loaded as pending — a human must approve each call.
Rejected / declined numbers get retry rules (next day etc.) but still need human approve.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
QUEUE_FILE = DATA_DIR / "call_queue.json"
_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


@dataclass
class QueueLead:
    id: str
    phone_number: str
    contact_name: str
    email: str = ""
    company_name: str = ""
    notes: str = ""
    status: str = "pending_approval"  # pending_approval | approved | calling | completed | declined | failed | needs_human
    attempt_count: int = 0
    max_attempts: int = 3
    next_eligible_at: Optional[str] = None
    last_outcome: str = ""
    created_at: str = field(default_factory=lambda: _iso(_now()))
    updated_at: str = field(default_factory=lambda: _iso(_now()))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _ensure_store() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not QUEUE_FILE.exists():
        QUEUE_FILE.write_text("[]", encoding="utf-8")


def load_queue() -> List[Dict[str, Any]]:
    _ensure_store()
    with _lock:
        try:
            return json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return []


def save_queue(items: List[Dict[str, Any]]) -> None:
    _ensure_store()
    with _lock:
        QUEUE_FILE.write_text(json.dumps(items, indent=2), encoding="utf-8")


def add_leads(leads: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    items = load_queue()
    created = []
    max_attempts = int(os.getenv("CALL_MAX_ATTEMPTS", "3"))
    for raw in leads:
        lead = QueueLead(
            id=uuid.uuid4().hex[:10],
            phone_number=raw["phone_number"],
            contact_name=raw["contact_name"],
            email=raw.get("email", ""),
            company_name=raw.get("company_name", ""),
            notes=raw.get("notes", ""),
            max_attempts=max_attempts,
            status="pending_approval",
        )
        d = lead.to_dict()
        items.append(d)
        created.append(d)
    save_queue(items)
    return created


def get_lead(lead_id: str) -> Optional[Dict[str, Any]]:
    for item in load_queue():
        if item.get("id") == lead_id:
            return item
    return None


def update_lead(lead_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
    items = load_queue()
    for i, item in enumerate(items):
        if item.get("id") == lead_id:
            item.update(fields)
            item["updated_at"] = _iso(_now())
            items[i] = item
            save_queue(items)
            return item
    return None


def list_leads(status: Optional[str] = None) -> List[Dict[str, Any]]:
    items = load_queue()
    if status:
        return [x for x in items if x.get("status") == status]
    return items


def approve_lead(lead_id: str) -> Optional[Dict[str, Any]]:
    lead = get_lead(lead_id)
    if not lead:
        return None
    # Respect retry window
    next_at = lead.get("next_eligible_at")
    if next_at:
        try:
            if _now() < datetime.fromisoformat(next_at):
                return {**lead, "error": "not_eligible_yet", "next_eligible_at": next_at}
        except Exception:
            pass
    if lead.get("attempt_count", 0) >= lead.get("max_attempts", 3):
        return {**lead, "error": "max_attempts_reached"}
    return update_lead(lead_id, status="approved")


def mark_outcome(lead_id: str, outcome: str, *, human_needed: bool = False) -> Optional[Dict[str, Any]]:
    """
    outcome: answered | declined | no_answer | busy | failed | completed | transferred
    Declined / no_answer → schedule retry after CALL_RETRY_DAYS (still needs human approve).
    """
    lead = get_lead(lead_id)
    if not lead:
        return None

    attempts = int(lead.get("attempt_count", 0)) + 1
    retry_days = int(os.getenv("CALL_RETRY_DAYS", "1"))
    fields: Dict[str, Any] = {
        "attempt_count": attempts,
        "last_outcome": outcome,
    }

    if human_needed or outcome == "transferred":
        fields["status"] = "needs_human"
        fields["next_eligible_at"] = None
    elif outcome in ("declined", "no_answer", "busy", "failed", "rejected"):
        fields["status"] = "pending_approval"
        fields["next_eligible_at"] = _iso(_now() + timedelta(days=retry_days))
        fields["notes"] = (
            f"{lead.get('notes', '')} | retry after decline/miss "
            f"(attempt {attempts}, wait {retry_days}d)"
        ).strip(" |")
    elif outcome in ("answered", "completed"):
        fields["status"] = "completed"
        fields["next_eligible_at"] = None
    else:
        fields["status"] = "pending_approval"

    return update_lead(lead_id, **fields)


def eligible_for_approval() -> List[Dict[str, Any]]:
    """Leads waiting for human approve, and past any retry wait."""
    out = []
    now = _now()
    for lead in load_queue():
        if lead.get("status") not in ("pending_approval", "approved"):
            continue
        if lead.get("attempt_count", 0) >= lead.get("max_attempts", 3):
            continue
        next_at = lead.get("next_eligible_at")
        if next_at:
            try:
                if now < datetime.fromisoformat(next_at):
                    continue
            except Exception:
                pass
        out.append(lead)
    return out
