"""Live call cart — items appear on the frontend one-by-one while ordering."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from services import store


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _key(phone: str = "", lead_id: str = "") -> str:
    return (lead_id or phone or "guest").strip() or "guest"


def get_live(session_key: str) -> Optional[Dict[str, Any]]:
    for o in store.load_all("live_orders"):
        if o.get("session_key") == session_key and o.get("status") == "live":
            return o
    return None


def upsert_live(order: Dict[str, Any]) -> Dict[str, Any]:
    items = store.load_all("live_orders")
    key = order.get("session_key")
    out = []
    replaced = False
    for o in items:
        if o.get("session_key") == key and o.get("status") == "live":
            out.append(order)
            replaced = True
        else:
            out.append(o)
    if not replaced:
        out.insert(0, order)
    # rewrite file
    from pathlib import Path
    import json

    p = Path(__file__).resolve().parent.parent / "data" / "live_orders.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return order


def add_item(
    *,
    session_key: str,
    item_name: str,
    qty: int,
    unit_price: float,
    customer_name: str = "",
    customer_phone: str = "",
    customer_email: str = "",
    currency: str = "PKR",
) -> Dict[str, Any]:
    order = get_live(session_key) or {
        "id": "LIVE-" + uuid.uuid4().hex[:8].upper(),
        "session_key": session_key,
        "status": "live",
        "type": "live_order",
        "customer_name": customer_name,
        "customer_phone": customer_phone,
        "customer_email": customer_email,
        "currency": currency,
        "items": [],
        "total": 0.0,
        "created_at": _now(),
    }
    if customer_name:
        order["customer_name"] = customer_name
    if customer_phone:
        order["customer_phone"] = customer_phone
    if customer_email:
        order["customer_email"] = customer_email

    qty = max(1, int(qty))
    unit = float(unit_price)
    line_total = round(qty * unit, 2)
    # merge same item name
    merged = False
    for it in order["items"]:
        if it["name"].lower() == item_name.lower() and float(it["unit_price"]) == unit:
            it["qty"] = int(it["qty"]) + qty
            it["line_total"] = round(it["qty"] * float(it["unit_price"]), 2)
            merged = True
            break
    if not merged:
        order["items"].append(
            {
                "name": item_name,
                "qty": qty,
                "unit_price": unit,
                "line_total": line_total,
                "added_at": _now(),
            }
        )
    order["total"] = round(sum(float(i["line_total"]) for i in order["items"]), 2)
    order["updated_at"] = _now()
    return upsert_live(order)


def clear_live(session_key: str) -> None:
    items = [o for o in store.load_all("live_orders") if not (o.get("session_key") == session_key and o.get("status") == "live")]
    from pathlib import Path
    import json

    p = Path(__file__).resolve().parent.parent / "data" / "live_orders.json"
    p.write_text(json.dumps(items, indent=2), encoding="utf-8")


def mark_completed(session_key: str, invoice_id: str) -> None:
    order = get_live(session_key)
    if not order:
        return
    order["status"] = "completed"
    order["invoice_id"] = invoice_id
    order["updated_at"] = _now()
    # keep a completed copy then remove live
    store.append("live_orders_history", order)
    clear_live(session_key)
