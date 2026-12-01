"""
Multi-industry knowledge bases + phone/agent binding.

Rule: one phone number → one company/industry only.
Each industry has its own KB, agent display name, LiveKit agent_name, and Telnyx number.
This process uses the "active" industry (or INDUSTRY_ID / AGENT_NAME match).
"""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
_lock = threading.Lock()
_FILE = "industries"


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def _path() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR / f"{_FILE}.json"


def _load() -> Dict[str, Any]:
    p = _path()
    if not p.exists():
        return {"active_id": None, "items": []}
    with _lock:
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {"active_id": None, "items": []}


def _save(data: Dict[str, Any]) -> None:
    with _lock:
        _path().write_text(json.dumps(data, indent=2), encoding="utf-8")


def _norm_phone(phone: Optional[str]) -> str:
    if not phone:
        return ""
    digits = re.sub(r"\D+", "", str(phone))
    if digits.startswith("00"):
        digits = digits[2:]
    return digits


def _kfc_seed() -> Dict[str, Any]:
    """Current live restaurant agent — preserved as first industry."""
    from knowledge_base import (
        COMPANY_INFO,
        DECLINED_MESSAGE_EN,
        FAQ,
        INBOUND_GREETING_EN,
        MENU,
        OUTBOUND_GREETING_EN,
        RESERVATION_THANKS_EN,
        TRANSFER_MESSAGE_EN,
    )

    faq_list = [
        {
            "id": k,
            "question": v.get("question_en", ""),
            "answer": v.get("answer_en", ""),
        }
        for k, v in FAQ.items()
    ]
    menu_list = [
        {"id": k, "name": v["name"], "unit_price": v["unit_price"]}
        for k, v in MENU.items()
    ]
    return {
        "id": "ind_kfc",
        "name": "KFC Pakistan",
        "industry": "restaurant",
        "niche": "restaurant",
        "target": "dine-in and delivery customers",
        # Prefer .env; do not hardcode a demo inbound number into the product
        "phone_number": (os.getenv("TELNYX_PHONE_NUMBER") or "").strip(),
        "agent_name": os.getenv("AGENT_NAME", "slic-faq-agent"),
        "agent_display_name": "Ayesha",
        "voice": "female",
        "realtime_voice": "coral",
        "language": "English",
        "country": "Pakistan",
        "supports_orders": True,
        "supports_reservations": True,
        "supports_meetings": True,
        "active": True,
        "company": dict(COMPANY_INFO),
        "menu": menu_list,
        "faq": faq_list,
        "greetings": {
            "inbound_en": INBOUND_GREETING_EN,
            "outbound_en": OUTBOUND_GREETING_EN,
            "reservation_thanks_en": RESERVATION_THANKS_EN,
            "transfer_en": TRANSFER_MESSAGE_EN,
            "declined_en": DECLINED_MESSAGE_EN,
        },
        "notes": "One number handles KFC only. Do not reuse this number for another industry.",
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
    }


def _blank_industry(
    *,
    name: str,
    industry: str,
    phone_number: str = "",
    agent_name: str = "",
) -> Dict[str, Any]:
    return {
        "id": f"ind_{uuid.uuid4().hex[:8]}",
        "name": name,
        "industry": industry,
        "niche": industry,
        "target": "",
        "phone_number": phone_number,
        "agent_name": agent_name or f"{industry}-agent",
        "agent_display_name": "Alex",
        "voice": "female",
        "realtime_voice": "coral",
        "language": "English",
        "country": "Pakistan",
        "supports_orders": industry == "restaurant",
        "supports_reservations": industry == "restaurant",
        "supports_meetings": True,
        "active": False,
        "company": {
            "name": name,
            "short_name": name,
            "tagline": "",
            "helpline": "",
            "website": "",
            "hours_en": "",
            "currency": "PKR",
        },
        "menu": [],
        "faq": [
            {
                "id": "about",
                "question": f"What does {name} do?",
                "answer": f"Tell callers briefly what {name} offers. Update this FAQ in CRM.",
            }
        ],
        "greetings": {
            "inbound_en": f"Hi! Thanks for calling {name}. How can I help you today?",
            "outbound_en": f"Hi, this is a quick call from {name}. Is now a good time?",
            "reservation_thanks_en": "You're all set — thanks for choosing us!",
            "transfer_en": "Of course — let me connect you with a teammate.",
            "declined_en": "No worries at all — thanks for your time. Take care!",
        },
        "notes": "Assign a UNIQUE phone number. One number = one company only. Run a separate agent worker with matching agent_name for this industry.",
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
    }


def ensure_seeded() -> Dict[str, Any]:
    data = _load()
    items = data.get("items") or []
    if not items:
        kfc = _kfc_seed()
        # Example second industry slot (disabled until you assign a different number + agent)
        other = _blank_industry(
            name="New Industry (template)",
            industry="general",
            phone_number="",
            agent_name="industry-2-agent",
        )
        other["id"] = "ind_template"
        data = {"active_id": kfc["id"], "items": [kfc, other]}
        _save(data)
        return data
    if not data.get("active_id") and items:
        data["active_id"] = items[0]["id"]
        items[0]["active"] = True
        _save(data)
    return data


def list_industries() -> List[Dict[str, Any]]:
    return list(ensure_seeded().get("items") or [])


def get_industry(industry_id: str) -> Optional[Dict[str, Any]]:
    for x in list_industries():
        if x.get("id") == industry_id:
            return x
    return None


def get_active() -> Dict[str, Any]:
    """Industry used by this running agent process."""
    ensure_seeded()
    env_id = (os.getenv("INDUSTRY_ID") or "").strip()
    if env_id:
        found = get_industry(env_id)
        if found:
            return found

    agent_name = (os.getenv("AGENT_NAME") or "").strip()
    if agent_name:
        for x in list_industries():
            if (x.get("agent_name") or "").strip() == agent_name:
                return x

    data = _load()
    active_id = data.get("active_id")
    if active_id:
        found = get_industry(active_id)
        if found:
            return found
    items = list_industries()
    return items[0] if items else _kfc_seed()


def get_by_phone(phone: Optional[str]) -> Optional[Dict[str, Any]]:
    """Match inbound dialed / our company number → industry (one number = one company)."""
    want = _norm_phone(phone)
    if not want:
        return None
    for x in list_industries():
        theirs = _norm_phone(x.get("phone_number"))
        if theirs and (theirs == want or theirs.endswith(want[-10:]) or want.endswith(theirs[-10:])):
            return x
    return None


def resolve_industry(
    *,
    industry_id: Optional[str] = None,
    our_number: Optional[str] = None,
) -> Dict[str, Any]:
    if industry_id:
        found = get_industry(industry_id)
        if found:
            return found
    by_phone = get_by_phone(our_number)
    if by_phone:
        return by_phone
    return get_active()


def set_active(industry_id: str) -> Dict[str, Any]:
    data = ensure_seeded()
    found = None
    for x in data["items"]:
        x["active"] = x.get("id") == industry_id
        if x["active"]:
            found = x
    if not found:
        raise KeyError(industry_id)
    data["active_id"] = industry_id
    _save(data)
    return found


def create_industry(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = ensure_seeded()
    phone = (payload.get("phone_number") or "").strip()
    if phone:
        clash = get_by_phone(phone)
        if clash:
            raise ValueError(
                f"Phone {phone} already assigned to '{clash.get('name')}'. "
                "One number = one company only."
            )
    base = _blank_industry(
        name=payload.get("name") or "New Company",
        industry=payload.get("industry") or payload.get("niche") or "general",
        phone_number=phone,
        agent_name=payload.get("agent_name") or "",
    )
    for key in (
        "agent_display_name",
        "voice",
        "realtime_voice",
        "language",
        "country",
        "niche",
        "target",
        "supports_orders",
        "supports_reservations",
        "supports_meetings",
        "notes",
    ):
        if key in payload and payload[key] is not None:
            base[key] = payload[key]
    if isinstance(payload.get("company"), dict):
        base["company"].update(payload["company"])
    data["items"].append(base)
    _save(data)
    return base


def update_industry(industry_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
    data = ensure_seeded()
    for i, x in enumerate(data["items"]):
        if x.get("id") != industry_id:
            continue
        phone = patch.get("phone_number")
        if phone is not None:
            phone = str(phone).strip()
            if phone:
                clash = get_by_phone(phone)
                if clash and clash.get("id") != industry_id:
                    raise ValueError(
                        f"Phone {phone} already assigned to '{clash.get('name')}'. "
                        "One number = one company only."
                    )
            x["phone_number"] = phone

        for key in (
            "name",
            "industry",
            "niche",
            "target",
            "agent_name",
            "agent_display_name",
            "voice",
            "realtime_voice",
            "language",
            "country",
            "supports_orders",
            "supports_reservations",
            "supports_meetings",
            "notes",
        ):
            if key in patch and patch[key] is not None:
                x[key] = patch[key]

        if isinstance(patch.get("company"), dict):
            x.setdefault("company", {}).update(patch["company"])
        if isinstance(patch.get("greetings"), dict):
            x.setdefault("greetings", {}).update(patch["greetings"])
        if "menu" in patch and isinstance(patch["menu"], list):
            x["menu"] = patch["menu"]
        if "faq" in patch and isinstance(patch["faq"], list):
            x["faq"] = patch["faq"]

        x["updated_at"] = _now_iso()
        data["items"][i] = x
        _save(data)
        return x
    raise KeyError(industry_id)


def delete_industry(industry_id: str) -> bool:
    data = ensure_seeded()
    if industry_id == "ind_kfc":
        raise ValueError("Cannot delete the seeded KFC industry. Update it instead.")
    before = len(data["items"])
    data["items"] = [x for x in data["items"] if x.get("id") != industry_id]
    if len(data["items"]) == before:
        return False
    if data.get("active_id") == industry_id:
        data["active_id"] = data["items"][0]["id"] if data["items"] else None
        for x in data["items"]:
            x["active"] = x.get("id") == data["active_id"]
    _save(data)
    return True


def menu_as_dict(industry: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
    ind = industry or get_active()
    out: Dict[str, Dict[str, Any]] = {}
    for i, row in enumerate(ind.get("menu") or []):
        key = row.get("id") or f"item_{i}"
        out[key] = {
            "name": row.get("name") or key,
            "unit_price": float(row.get("unit_price") or 0),
        }
    return out


def menu_price_list_text(industry: Optional[Dict[str, Any]] = None) -> str:
    menu = menu_as_dict(industry)
    if not menu:
        return "(no priced items — update KB in CRM)"
    cur = (industry or get_active()).get("company", {}).get("currency", "PKR")
    return "\n".join(f"- {v['name']}: {cur} {v['unit_price']}" for v in menu.values())


def faq_text(industry: Optional[Dict[str, Any]] = None) -> str:
    ind = industry or get_active()
    lines = []
    for item in ind.get("faq") or []:
        q = (item.get("question") or "").strip()
        ans = (item.get("answer") or "").replace("\n", " ").strip()
        if len(ans) > 120:
            ans = ans[:117] + "..."
        if q:
            lines.append(f"- {q}: {ans}")
    return "\n".join(lines) if lines else "(FAQ empty — update in CRM Knowledge)"


def sync_settings_from_industry(industry: Dict[str, Any]) -> None:
    """Keep CRM settings labels aligned with the active industry."""
    try:
        from services import crm

        crm.update_settings(
            {
                "agent_display_name": industry.get("agent_display_name"),
                "voice": industry.get("voice"),
                "realtime_voice": industry.get("realtime_voice"),
                "country": industry.get("country"),
                "language": industry.get("language"),
                "niche": industry.get("niche") or industry.get("industry"),
                "target": industry.get("target"),
                "active_industry_id": industry.get("id"),
            }
        )
    except Exception:
        pass
