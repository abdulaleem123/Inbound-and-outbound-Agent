"""
CRM layer for Voice Agent (restaurant inbound/outbound voice stays the same).
Tracks: leads, calls, conversations, ratings, agent settings, follow-ups (Mon/Thu/Sat).
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
_lock = threading.Lock()

# Default Mon/Thu/Sat — overridable via settings.follow_up_days
FOLLOW_UP_WEEKDAYS = {0, 3, 5}  # Mon=0 … Sun=6
_DAY_NAME_TO_IDX = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: Optional[datetime] = None) -> str:
    return (dt or _now()).astimezone(timezone.utc).isoformat()


def _path(name: str, default: Any) -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    p = DATA_DIR / f"crm_{name}.json"
    if not p.exists():
        p.write_text(json.dumps(default, indent=2), encoding="utf-8")
    return p


def _load(name: str, default: Any):
    with _lock:
        try:
            return json.loads(_path(name, default).read_text(encoding="utf-8"))
        except Exception:
            return default if not isinstance(default, dict) else dict(default)


def _save(name: str, data: Any, default: Any) -> None:
    with _lock:
        _path(name, default).write_text(json.dumps(data, indent=2), encoding="utf-8")


# ── Agent settings (CRM-configurable; voice stack still restaurant LiveKit/Telnyx) ──

DEFAULT_SETTINGS = {
    "voice": "female",  # female | male → maps to realtime voice
    "country": "Pakistan",
    "language": "English",
    "niche": "restaurant",
    "target": "dine-in and delivery customers",
    "agent_display_name": "Ayesha",
    "realtime_voice": "coral",
    "follow_up_days": ["monday", "thursday", "saturday"],  # customizable
    "follow_up_hour_utc": 10,
    "auto_call_on_upload": False,  # keep human approve by default for restaurant
    "active_industry_id": "ind_kfc",  # one number / one KB company at a time for this deploy
    # Privacy / recording management
    "privacy_notice": (
        "Calls may be transcribed for quality and CRM follow-up. "
        "Customer data is stored only for business operations. "
        "Request deletion anytime via CRM retention controls."
    ),
    "store_transcripts": True,
    "recording_enabled": False,  # LiveKit egress when you turn this on later
    "recording_consent_required": True,
    "data_retention_days": 90,
    "campaign_dial_mode": "manual",  # manual = approve each | auto = campaign dials queue when running
}


def get_settings() -> Dict[str, Any]:
    data = _load("settings", DEFAULT_SETTINGS.copy())
    out = DEFAULT_SETTINGS.copy()
    out.update(data or {})
    return out


def update_settings(patch: Dict[str, Any]) -> Dict[str, Any]:
    cur = get_settings()
    for k, v in patch.items():
        if v is not None:
            cur[k] = v
    # Map male/female to a realtime voice hint
    if cur.get("voice") == "male" and cur.get("realtime_voice") in ("coral", "shimmer", ""):
        cur["realtime_voice"] = "ash"
    elif cur.get("voice") == "female" and cur.get("realtime_voice") in ("ash", "verse", ""):
        cur["realtime_voice"] = "coral"
    _save("settings", cur, DEFAULT_SETTINGS.copy())
    return cur


# ── Leads ──

def list_leads(status: Optional[str] = None, rating: Optional[str] = None) -> List[Dict[str, Any]]:
    items = _load("leads", [])
    if status:
        items = [x for x in items if x.get("status") == status]
    if rating:
        items = [x for x in items if x.get("rating") == rating]
    return items


def get_lead(lead_id: str) -> Optional[Dict[str, Any]]:
    for x in list_leads():
        if x.get("id") == lead_id:
            return x
    return None


def upsert_lead(**fields: Any) -> Dict[str, Any]:
    items = _load("leads", [])
    lead_id = fields.get("id")
    phone = (fields.get("phone") or fields.get("phone_number") or "").strip()
    found = None
    for i, x in enumerate(items):
        if lead_id and x.get("id") == lead_id:
            found = i
            break
        if phone and x.get("phone") == phone:
            found = i
            break
    if found is None:
        lead = {
            "id": lead_id or uuid.uuid4().hex[:10],
            "name": fields.get("name") or fields.get("contact_name") or "",
            "phone": phone,
            "email": fields.get("email") or "",
            "company": fields.get("company") or fields.get("company_name") or "",
            "notes": fields.get("notes") or "",
            "status": fields.get("status") or "processed",  # processed | calling | completed | follow_up
            "rating": fields.get("rating") or "cold",  # hot | warm | cold
            "meeting_booked": bool(fields.get("meeting_booked") or False),
            "reservation_booked": bool(fields.get("reservation_booked") or False),
            "order_placed": bool(fields.get("order_placed") or False),
            "source": fields.get("source") or "manual",
            "follow_up_at": fields.get("follow_up_at"),
            "last_call_at": fields.get("last_call_at"),
            "call_count": int(fields.get("call_count") or 0),
            "created_at": _iso(),
            "updated_at": _iso(),
        }
        items.insert(0, lead)
        _save("leads", items, [])
        return lead

    lead = items[found]
    for k, v in fields.items():
        if k in ("id", "phone_number", "contact_name", "company_name"):
            continue
        if v is not None and k != "phone":
            lead[k] = v
    if phone:
        lead["phone"] = phone
    if fields.get("name") or fields.get("contact_name"):
        lead["name"] = fields.get("name") or fields.get("contact_name")
    if fields.get("company") or fields.get("company_name"):
        lead["company"] = fields.get("company") or fields.get("company_name")
    lead["updated_at"] = _iso()
    items[found] = lead
    _save("leads", items, [])
    return lead


def normalize_rating(
    rating: str,
    *,
    reason: str = "",
    order_placed: bool = False,
    reservation_booked: bool = False,
    meeting_booked: bool = False,
) -> str:
    """
    Hot = genuine buying / booking intent only.
    Sharing name/email/phone alone is NEVER enough for hot.
    """
    rating = (rating or "cold").lower().strip()
    if rating not in ("hot", "warm", "cold"):
        rating = "cold"
    reason_l = (reason or "").lower()
    buying = (
        order_placed
        or reservation_booked
        or meeting_booked
        or any(
            k in reason_l
            for k in (
                "order",
                "buy",
                "purchase",
                "invoice",
                "reservation",
                "booked table",
                "book table",
                "meeting booked",
                "wants to buy",
                "ready to order",
                "placing order",
                "confirmed order",
            )
        )
    )
    contact_only = any(
        k in reason_l
        for k in ("shared email", "gave email", "shared number", "contact details", "name and email")
    ) and not buying
    if rating == "hot" and not buying:
        # Downgrade: contact details / friendly chat ≠ hot
        return "warm" if not contact_only or "friendly" in reason_l or "interested" in reason_l else "warm"
    if rating == "hot" and buying:
        return "hot"
    return rating


def rate_lead(lead_id: str, rating: str, reason: str = "") -> Optional[Dict[str, Any]]:
    lead = get_lead(lead_id)
    if not lead:
        return None
    rating = normalize_rating(
        rating,
        reason=reason,
        order_placed=bool(lead.get("order_placed")),
        reservation_booked=bool(lead.get("reservation_booked")),
        meeting_booked=bool(lead.get("meeting_booked")) or "meeting" in (reason or "").lower(),
    )
    return upsert_lead(
        id=lead_id,
        rating=rating,
        notes=((lead.get("notes") or "") + (f" | rating:{reason}" if reason else "")).strip(" |"),
        meeting_booked=lead.get("meeting_booked") or ("meeting" in (reason or "").lower() and rating == "hot"),
    )


def follow_up_weekdays() -> set:
    """Weekday indexes from CRM settings (customizable)."""
    days = get_settings().get("follow_up_days") or ["monday", "thursday", "saturday"]
    idxs = set()
    for d in days:
        key = str(d).strip().lower()
        if key in _DAY_NAME_TO_IDX:
            idxs.add(_DAY_NAME_TO_IDX[key])
        else:
            try:
                n = int(key)
                if 0 <= n <= 6:
                    idxs.add(n)
            except Exception:
                pass
    return idxs or set(FOLLOW_UP_WEEKDAYS)


def next_follow_up_date(after: Optional[datetime] = None) -> str:
    """Next configured follow-up weekday at follow_up_hour_utc."""
    hour = int(get_settings().get("follow_up_hour_utc") or 10)
    days = follow_up_weekdays()
    dt = (after or _now()) + timedelta(days=1)
    for _ in range(14):
        if dt.weekday() in days:
            return _iso(dt.replace(hour=hour, minute=0, second=0, microsecond=0))
        dt += timedelta(days=1)
    return _iso(dt)


def schedule_follow_up(lead_id: str) -> Optional[Dict[str, Any]]:
    lead = get_lead(lead_id)
    if not lead:
        return None
    return upsert_lead(
        id=lead_id,
        status="follow_up",
        follow_up_at=next_follow_up_date(),
    )


def import_contacts(rows: List[Dict[str, Any]], *, source: str = "excel") -> List[Dict[str, Any]]:
    created = []
    for raw in rows:
        lead = upsert_lead(
            name=raw.get("contact_name") or raw.get("name") or "",
            phone=raw.get("phone_number") or raw.get("phone") or "",
            email=raw.get("email") or "",
            company=raw.get("company_name") or raw.get("company") or "",
            notes=raw.get("notes") or "",
            status="processed",
            rating="cold",
            source=source,
        )
        created.append(lead)
    return created


# ── Calls ──

def list_calls(limit: int = 200) -> List[Dict[str, Any]]:
    return (_load("calls", []) or [])[:limit]


def start_call(
    *,
    direction: str,
    phone: str = "",
    contact_name: str = "",
    lead_id: str = "",
    room: str = "",
) -> Dict[str, Any]:
    call = {
        "id": "CALL-" + uuid.uuid4().hex[:8].upper(),
        "direction": direction,  # inbound | outbound
        "phone": phone,
        "contact_name": contact_name,
        "lead_id": lead_id,
        "room": room,
        "status": "ringing",  # ringing | answered | hung_up | failed | completed
        "started_at": _iso(),
        "answered_at": None,
        "ended_at": None,
        "duration_sec": 0,
        "hangup_by": "",
        "meeting_booked": False,
        "recording_url": "",
        "transcript": [],
    }
    items = _load("calls", [])
    items.insert(0, call)
    _save("calls", items, [])

    if phone or lead_id:
        upsert_lead(
            id=lead_id or None,
            phone=phone,
            name=contact_name,
            status="calling",
            last_call_at=_iso(),
            source="call",
        )
        existing = get_lead(lead_id) if lead_id else None
        if existing:
            upsert_lead(id=existing["id"], call_count=int(existing.get("call_count") or 0) + 1)
    return call


def update_call(call_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
    items = _load("calls", [])
    for i, c in enumerate(items):
        if c.get("id") == call_id:
            c.update({k: v for k, v in fields.items() if v is not None})
            items[i] = c
            _save("calls", items, [])
            return c
    return None


def answer_call(call_id: str) -> Optional[Dict[str, Any]]:
    return update_call(call_id, status="answered", answered_at=_iso())


def _call_duration_sec(call: Dict[str, Any], ended: Optional[datetime] = None) -> int:
    """Prefer answered→ended; fall back to transcript span if hangup hook was missed."""
    ended = ended or _now()
    started = call.get("answered_at") or call.get("started_at")
    dur = 0
    try:
        if started:
            dur = int((ended - datetime.fromisoformat(started)).total_seconds())
    except Exception:
        dur = 0
    if dur <= 0:
        tr = call.get("transcript") or []
        times = []
        for t in tr:
            try:
                times.append(datetime.fromisoformat(t.get("at")))
            except Exception:
                pass
        if len(times) >= 2:
            dur = int((max(times) - min(times)).total_seconds())
        elif len(times) == 1 and started:
            try:
                dur = int((times[0] - datetime.fromisoformat(started)).total_seconds())
            except Exception:
                pass
    return max(0, dur)


def end_call(call_id: str, *, status: str = "hung_up", hangup_by: str = "caller") -> Optional[Dict[str, Any]]:
    items = _load("calls", [])
    for i, c in enumerate(items):
        if c.get("id") == call_id:
            ended = _now()
            c["ended_at"] = _iso(ended)
            c["duration_sec"] = _call_duration_sec(c, ended)
            c["status"] = status
            c["hangup_by"] = hangup_by
            items[i] = c
            _save("calls", items, [])
            if c.get("lead_id"):
                upsert_lead(id=c["lead_id"], status="completed", last_call_at=_iso(ended))
            return c
    return None


def finalize_open_calls() -> int:
    """Backfill duration/status for calls that never got end_call (e.g. room deleted)."""
    items = _load("calls", [])
    n = 0
    for i, c in enumerate(items):
        if c.get("ended_at") and int(c.get("duration_sec") or 0) > 0:
            continue
        if c.get("status") in ("failed",) and not (c.get("transcript") or []):
            continue
        dur = _call_duration_sec(c)
        if dur <= 0 and not c.get("transcript"):
            continue
        if not c.get("ended_at"):
            # last transcript time or now
            ended = _now()
            tr = c.get("transcript") or []
            if tr:
                try:
                    ended = datetime.fromisoformat(tr[-1].get("at"))
                except Exception:
                    pass
            c["ended_at"] = _iso(ended)
            c["duration_sec"] = _call_duration_sec(c, ended)
            if c.get("status") in ("ringing", "answered"):
                c["status"] = "hung_up"
            if not c.get("hangup_by"):
                c["hangup_by"] = "system"
            items[i] = c
            n += 1
        elif int(c.get("duration_sec") or 0) <= 0 and dur > 0:
            c["duration_sec"] = dur
            items[i] = c
            n += 1
    if n:
        _save("calls", items, [])
    return n


def append_transcript(call_id: str, role: str, text: str) -> Optional[Dict[str, Any]]:
    if get_settings().get("store_transcripts") is False:
        return None
    items = _load("calls", [])
    for i, c in enumerate(items):
        if c.get("id") == call_id:
            tr = c.get("transcript") or []
            tr.append({"role": role, "text": text, "at": _iso()})
            c["transcript"] = tr
            items[i] = c
            _save("calls", items, [])
            # mirror conversation
            upsert_conversation_from_call(c)
            return c
    return None


# ── Conversations (CRM page) ──

def list_conversations(limit: int = 200) -> List[Dict[str, Any]]:
    return (_load("conversations", []) or [])[:limit]


def upsert_conversation_from_call(call: Dict[str, Any]) -> Dict[str, Any]:
    items = _load("conversations", [])
    cid = call.get("id")
    found = None
    prev: Dict[str, Any] = {}
    for i, x in enumerate(items):
        if x.get("call_id") == cid:
            found = i
            prev = dict(x)
            break
    conv = {
        "id": prev.get("id") if found is not None else "CONV-" + uuid.uuid4().hex[:8].upper(),
        "call_id": cid,
        "direction": call.get("direction"),
        "phone": call.get("phone") or prev.get("phone") or "",
        "contact_name": call.get("contact_name") or prev.get("contact_name") or "",
        "email": prev.get("email") or "",
        "lead_id": call.get("lead_id") or prev.get("lead_id") or "",
        "transcript": call.get("transcript") or prev.get("transcript") or [],
        "recording_url": call.get("recording_url") or prev.get("recording_url") or "",
        "transcript_file": call.get("transcript_file") or prev.get("transcript_file") or "",
        "meeting_booked": bool(call.get("meeting_booked") or prev.get("meeting_booked")),
        "reservation_booked": bool(prev.get("reservation_booked")),
        "order_placed": bool(prev.get("order_placed")),
        "rating": prev.get("rating") or "cold",
        "collected": {
            "name": (prev.get("collected") or {}).get("name") or call.get("contact_name") or "",
            "phone": (prev.get("collected") or {}).get("phone") or call.get("phone") or "",
            "email": (prev.get("collected") or {}).get("email") or prev.get("email") or "",
        },
        "updated_at": _iso(),
        "created_at": prev.get("created_at") if found is not None else _iso(),
    }
    if call.get("lead_id"):
        lead = get_lead(call["lead_id"])
        if lead:
            conv["email"] = lead.get("email") or conv["email"] or ""
            conv["rating"] = lead.get("rating") or conv["rating"] or "cold"
            conv["meeting_booked"] = bool(lead.get("meeting_booked") or conv["meeting_booked"])
            conv["reservation_booked"] = bool(lead.get("reservation_booked") or conv["reservation_booked"])
            conv["order_placed"] = bool(lead.get("order_placed") or conv["order_placed"])
            conv["collected"] = {
                "name": lead.get("name") or conv["collected"]["name"],
                "phone": lead.get("phone") or conv["collected"]["phone"],
                "email": lead.get("email") or conv["collected"]["email"],
            }
    if found is None:
        items.insert(0, conv)
    else:
        items[found] = conv
    _save("conversations", items, [])
    return conv


def update_conversation(call_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
    items = _load("conversations", [])
    for i, c in enumerate(items):
        if c.get("call_id") == call_id or c.get("id") == call_id:
            # Deep-merge collected so email isn't wiped by partial updates
            if "collected" in fields and isinstance(fields["collected"], dict):
                merged = dict(c.get("collected") or {})
                for k, v in fields["collected"].items():
                    if v is not None and str(v).strip() != "":
                        merged[k] = v
                fields = {**fields, "collected": merged}
                if merged.get("email") and not fields.get("email"):
                    fields["email"] = merged["email"]
            c.update({k: v for k, v in fields.items() if v is not None})
            if fields.get("email"):
                c["email"] = fields["email"]
                collected = dict(c.get("collected") or {})
                collected["email"] = fields["email"]
                c["collected"] = collected
            c["updated_at"] = _iso()
            items[i] = c
            _save("conversations", items, [])
            return c
    return None


def capture_contact(
    *,
    call_id: Optional[str] = None,
    lead_id: Optional[str] = None,
    phone: str = "",
    name: str = "",
    email: str = "",
    meeting_booked: Optional[bool] = None,
    reservation_booked: Optional[bool] = None,
    order_placed: Optional[bool] = None,
) -> Dict[str, Any]:
    """Persist name/email/flags into lead + conversation whenever tools succeed."""
    email = (email or "").strip()
    name = (name or "").strip()
    phone = (phone or "").strip()
    lead = None
    if lead_id:
        lead = get_lead(lead_id)
    if not lead and phone:
        lead = upsert_lead(phone=phone, name=name, email=email, source="call")
    elif lead:
        lead = upsert_lead(
            id=lead["id"],
            phone=phone or lead.get("phone") or "",
            name=name or lead.get("name") or "",
            email=email or lead.get("email") or "",
            meeting_booked=True if meeting_booked else lead.get("meeting_booked"),
            reservation_booked=True if reservation_booked else lead.get("reservation_booked"),
            order_placed=True if order_placed else lead.get("order_placed"),
        )
    else:
        lead = upsert_lead(phone=phone or "unknown", name=name, email=email, source="call")

    if lead and meeting_booked:
        lead = upsert_lead(id=lead["id"], meeting_booked=True)
    if lead and reservation_booked:
        lead = upsert_lead(id=lead["id"], reservation_booked=True)
    if lead and order_placed:
        lead = upsert_lead(id=lead["id"], order_placed=True)

    conv_fields: Dict[str, Any] = {
        "email": email or (lead or {}).get("email") or "",
        "contact_name": name or (lead or {}).get("name") or "",
        "collected": {
            "name": name or (lead or {}).get("name") or "",
            "phone": phone or (lead or {}).get("phone") or "",
            "email": email or (lead or {}).get("email") or "",
        },
    }
    if meeting_booked is not None:
        conv_fields["meeting_booked"] = meeting_booked
    if reservation_booked is not None:
        conv_fields["reservation_booked"] = reservation_booked
    if order_placed is not None:
        conv_fields["order_placed"] = order_placed
    if call_id:
        update_conversation(call_id, **conv_fields)
        if lead:
            update_call(call_id, lead_id=lead.get("id"), contact_name=conv_fields["contact_name"])
    return {"lead": lead, "email": conv_fields["email"]}


# ── Dashboard ──

def apply_retention_policy() -> Dict[str, Any]:
    """Delete transcripts older than data_retention_days when store_transcripts rules apply."""
    settings = get_settings()
    days = int(settings.get("data_retention_days") or 90)
    cutoff = _now() - timedelta(days=days)
    removed_files = 0
    cleared_calls = 0
    transcripts_dir = DATA_DIR / "transcripts"
    if transcripts_dir.exists():
        for p in transcripts_dir.iterdir():
            if not p.is_file():
                continue
            try:
                mtime = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
                if mtime < cutoff:
                    p.unlink(missing_ok=True)
                    removed_files += 1
            except Exception:
                pass
    calls = _load("calls", [])
    for c in calls:
        try:
            started = c.get("started_at")
            if started and datetime.fromisoformat(started) < cutoff:
                if c.get("transcript"):
                    c["transcript"] = []
                    cleared_calls += 1
                c["transcript_file"] = ""
        except Exception:
            pass
    _save("calls", calls, [])
    # Mirror empty transcripts on old conversations
    convs = _load("conversations", [])
    for conv in convs:
        try:
            updated = conv.get("updated_at") or conv.get("created_at")
            if updated and datetime.fromisoformat(updated) < cutoff:
                conv["transcript"] = []
                conv["transcript_file"] = ""
        except Exception:
            pass
    _save("conversations", convs, [])
    return {
        "retention_days": days,
        "files_removed": removed_files,
        "calls_cleared": cleared_calls,
        "cutoff": _iso(cutoff),
    }


def dashboard() -> Dict[str, Any]:
    calls = list_calls(1000)
    leads = list_leads()
    total = len(calls)
    answered = len([c for c in calls if c.get("status") in ("answered", "completed", "hung_up") and c.get("answered_at")])
    hung_up = len([c for c in calls if c.get("status") == "hung_up"])
    failed = len([c for c in calls if c.get("status") == "failed"])
    inbound = len([c for c in calls if c.get("direction") == "inbound"])
    outbound = len([c for c in calls if c.get("direction") == "outbound"])
    meetings = len([c for c in calls if c.get("meeting_booked")]) + len(
        [l for l in leads if l.get("meeting_booked")]
    )
    follow_pending = len([l for l in leads if l.get("status") == "follow_up"])
    follow_done = len([l for l in leads if l.get("follow_up_at") and l.get("status") == "completed"])
    hot = len([l for l in leads if l.get("rating") == "hot"])
    warm = len([l for l in leads if l.get("rating") == "warm"])
    cold = len([l for l in leads if l.get("rating") == "cold"])

    # crude avg duration as response-speed proxy companion
    durs = [int(c.get("duration_sec") or 0) for c in calls if c.get("duration_sec")]
    avg_dur = round(sum(durs) / len(durs), 1) if durs else 0

    return {
        "total_calls": total,
        "calls_answered": answered,
        "calls_hung_up": hung_up,
        "calls_failed": failed,
        "inbound": inbound,
        "outbound": outbound,
        "follow_ups_pending": follow_pending,
        "follow_ups_done": follow_done,
        "meetings_booked": meetings,
        "leads_total": len(leads),
        "leads_hot": hot,
        "leads_warm": warm,
        "leads_cold": cold,
        "avg_call_duration_sec": avg_dur,
        "settings": get_settings(),
    }
