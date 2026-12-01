"""
api.py
KFC Pakistan — FastAPI Outbound + Human-in-the-Loop Queue

IMPORTANT: Uploading Excel/CSV does NOT auto-dial.
A human must approve each lead before the agent calls.

Run: python api.py
Docs: http://localhost:8000/docs
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import os
import time
import uuid
from typing import List, Optional

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from livekit import api
from livekit.protocol.agent_dispatch import CreateAgentDispatchRequest
from pydantic import BaseModel, Field

from fastapi.staticfiles import StaticFiles
from pathlib import Path

from services import call_queue, campaign, crm, industries, store
from services.booking_email import (
    book_meeting_and_email,
    book_reservation_and_email,
    create_order_invoice_and_email,
)
from services.mail import smtp_configured

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("kfc.api")

industries.ensure_seeded()
AGENT_NAME = os.getenv("AGENT_NAME") or industries.get_active().get("agent_name") or "slic-faq-agent"
LIVEKIT_URL = os.getenv("LIVEKIT_URL")
API_KEY = os.getenv("LIVEKIT_API_KEY")
API_SECRET = os.getenv("LIVEKIT_API_SECRET")
OUTBOUND_TRUNK = os.getenv("OUTBOUND_TRUNK_ID", "")

app = FastAPI(
    title="Voice Agent + CRM (Restaurant)",
    description=(
        "Restaurant inbound/outbound voice unchanged. "
        "CRM tracks calls, leads, conversations, ratings, follow-ups, meetings."
    ),
    version="5.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class Lead(BaseModel):
    phone_number: str
    contact_name: str
    email: str = ""
    company_name: str = ""
    notes: str = ""


class OutboundCallRequest(BaseModel):
    lead: Lead
    lead_id: str = ""


class BookMeetingRequest(BaseModel):
    customer_name: str
    customer_email: str
    customer_phone: str = ""
    when_iso: str = Field(..., description="ISO datetime, e.g. 2026-11-22T15:00:00+05:00")
    headcount: int = 0
    notes: str = ""
    amount_pkr: str = "0"


class BookReservationRequest(BaseModel):
    customer_name: str
    customer_email: str
    customer_phone: str = ""
    when_iso: str
    party_size: int = 2
    branch_or_city: str = ""
    notes: str = ""


class OrderItem(BaseModel):
    name: str
    qty: int = 1
    unit_price: float


class PlaceOrderRequest(BaseModel):
    customer_name: str
    customer_email: str
    customer_phone: str = ""
    items: List[OrderItem]
    notes: str = ""


def format_phone(raw: str) -> str:
    if raw is None:
        return ""
    raw = str(raw).strip()
    if not raw:
        return ""
    if "." in raw or "E" in raw.lower():
        try:
            raw = str(int(float(raw)))
        except Exception:
            pass
    digits = "".join(filter(str.isdigit, raw))
    if not digits:
        return ""
    # Pakistan local mobiles: 03xxxxxxxxx → +92…
    if len(digits) == 11 and digits.startswith("03"):
        digits = "92" + digits[1:]
    elif len(digits) == 10 and digits.startswith("3"):
        digits = "92" + digits
    elif len(digits) == 10:
        digits = "1" + digits
    return "+" + digits


def _row_get(row: dict, *keys: str) -> str:
    # case-insensitive + spaced header match
    lower_map = {str(k).strip().lower(): v for k, v in row.items() if k is not None}
    for key in keys:
        v = lower_map.get(key.lower())
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


async def dispatch_outbound_call_async(
    *,
    phone_number: str,
    contact_name: str,
    lead_id: str = "",
    email: str = "",
    company_name: str = "",
) -> str:
    phone = format_phone(phone_number)
    active = industries.get_active()
    agent_name = os.getenv("AGENT_NAME") or active.get("agent_name") or AGENT_NAME
    room_name = f"outbound-{uuid.uuid4().hex[:8]}"
    metadata = json.dumps({
        "direction": "outbound",
        "phone_number": phone,
        "contact_name": contact_name,
        "lead_id": lead_id,
        "email": email,
        "company_name": company_name,
        "industry_id": active.get("id"),
        "to_number": active.get("phone_number") or os.getenv("TELNYX_PHONE_NUMBER", ""),
    })

    logger.info(
        "Dispatching outbound → %s (%s) lead=%s industry=%s agent=%s",
        phone,
        contact_name,
        lead_id or "-",
        active.get("id"),
        agent_name,
    )
    t0 = time.monotonic()

    lk_api = api.LiveKitAPI(LIVEKIT_URL, API_KEY, API_SECRET)
    try:
        dispatch = await lk_api.agent_dispatch.create_dispatch(
            CreateAgentDispatchRequest(
                agent_name=agent_name,
                room=room_name,
                metadata=metadata,
            )
        )
        msg = f"Dispatch created: {dispatch.id} room:{room_name}"
        logger.info("Dispatch OK in %.1fs → %s", time.monotonic() - t0, msg)
        return msg
    finally:
        await lk_api.aclose()


def dispatch_outbound_call(**kwargs) -> str:
    return asyncio.run(dispatch_outbound_call_async(**kwargs))


def parse_lead_rows(rows: List[dict]) -> dict:
    """
    Real-life Excel/CSV rows:
    - name + number
    - number only
    - name + email + number
    - email + number
    Rows with no phone are kept as skipped (CRM note) — cannot dial without a number.
    """
    leads = []
    skipped = []
    for i, row in enumerate(rows, start=2):
        try:
            raw_phone = _row_get(
                row,
                "phone number", "phone", "mobile", "cell", "whatsapp",
                "contact number", "msisdn", "number",
            )
            name = _row_get(
                row,
                "name", "contact name", "contact_name", "full name",
                "customer name", "client", "lead name",
            )
            email = _row_get(row, "email", "e-mail", "mail")
            company = _row_get(row, "company name", "company", "organization", "org")
            notes = _row_get(row, "notes", "note", "comments", "remark")
            phone = format_phone(raw_phone) if raw_phone else ""
            if not phone:
                skipped.append({
                    "row": i,
                    "reason": "no_phone",
                    "name": name or "",
                    "email": email or "",
                })
                continue
            leads.append({
                "phone_number": phone,
                "contact_name": name or (email.split("@")[0] if email else "Unknown"),
                "email": email,
                "company_name": company,
                "notes": notes or (f"imported row {i}" if not name else ""),
            })
        except Exception as e:
            logger.warning("Row %s: %s", i, e)
            skipped.append({"row": i, "reason": str(e)})
    return {"leads": leads, "skipped": skipped}


def parse_csv(content: str) -> List[dict]:
    reader = csv.DictReader(io.StringIO(content))
    return parse_lead_rows(list(reader))["leads"]


def parse_upload_bytes(filename: str, raw: bytes) -> dict:
    name = (filename or "").lower()
    if name.endswith(".xlsx") or name.endswith(".xls"):
        try:
            import openpyxl
        except ImportError as e:
            raise HTTPException(
                status_code=400,
                detail="Excel support needs openpyxl. Export as CSV or pip install openpyxl.",
            ) from e
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=True)
        try:
            headers = [str(h).strip() if h is not None else f"col{i}" for i, h in enumerate(next(rows_iter))]
        except StopIteration:
            return {"leads": [], "skipped": []}
        dict_rows = []
        for vals in rows_iter:
            if not vals or all(v is None or str(v).strip() == "" for v in vals):
                continue
            dict_rows.append({headers[i]: vals[i] if i < len(vals) else "" for i in range(len(headers))})
        return parse_lead_rows(dict_rows)
    # CSV / TXT
    text = raw.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    return parse_lead_rows(list(reader))


FRONTEND_DIR = Path(__file__).resolve().parent / "frontend"


@app.get("/", response_class=HTMLResponse)
def home():
    crm_page = FRONTEND_DIR / "crm.html"
    if crm_page.exists():
        return crm_page.read_text(encoding="utf-8")
    return HTMLResponse("<h1>Voice CRM</h1><p>frontend/crm.html missing</p>")


@app.get("/ops", response_class=HTMLResponse)
def restaurant_ops():
    index = FRONTEND_DIR / "index.html"
    if index.exists():
        return index.read_text(encoding="utf-8")
    return HTMLResponse("<h1>Restaurant Ops</h1><p>frontend/index.html missing</p>")


@app.get("/health")
def health():
    return {
        "status": "ok",
        "agent": AGENT_NAME,
        "outbound_trunk": OUTBOUND_TRUNK or "NOT SET",
        "queue_total": len(call_queue.load_queue()),
        "pending_approval": len(call_queue.list_leads("pending_approval")),
        "needs_human": len(call_queue.list_leads("needs_human")),
        "retry_days": int(os.getenv("CALL_RETRY_DAYS", "1")),
        "max_attempts": int(os.getenv("CALL_MAX_ATTEMPTS", "3")),
    }


@app.post("/queue/upload")
async def upload_leads_to_queue(file: UploadFile = File(...)):
    """
    Upload CSV or Excel (.xlsx) → pending_approval.
    Handles name+phone, phone-only, name+email+phone, email+phone.
    Rows with no phone are skipped. Does NOT auto-dial until Campaign Auto / Approve.
    """
    name = (file.filename or "").lower()
    if not any(name.endswith(ext) for ext in (".csv", ".txt", ".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="Upload CSV or Excel (.xlsx).")
    raw = await file.read()
    parsed = parse_upload_bytes(file.filename or "leads.csv", raw)
    leads = parsed.get("leads") or []
    skipped = parsed.get("skipped") or []
    if not leads:
        raise HTTPException(
            status_code=400,
            detail=f"No dialable leads (need at least a phone). Skipped={len(skipped)}",
        )
    created = call_queue.add_leads(leads)
    crm.import_contacts(leads, source="excel")
    return {
        "status": "queued_for_approval",
        "auto_calling": False,
        "crm_status": "processed",
        "message": (
            "Leads saved. Campaign → Auto keeps dialing; Manual / Approve calls one-by-one. "
            f"Skipped rows without phone: {len(skipped)}."
        ),
        "leads_loaded": len(created),
        "skipped": skipped,
        "skipped_count": len(skipped),
        "leads": created,
    }


@app.get("/queue")
def get_queue(status: Optional[str] = None):
    items = call_queue.list_leads(status)
    return {"total": len(items), "leads": items}


@app.get("/queue/eligible")
def get_eligible():
    items = call_queue.eligible_for_approval()
    return {"total": len(items), "leads": items}


@app.post("/queue/approve/{lead_id}")
async def approve_and_call(lead_id: str, background_tasks: BackgroundTasks):
    """
    Human approve → only then dispatch outbound call.
    Respects retry window after declined/rejected calls.
    """
    result = call_queue.approve_lead(lead_id)
    if not result:
        raise HTTPException(status_code=404, detail="Lead not found")
    if result.get("error") == "not_eligible_yet":
        raise HTTPException(
            status_code=400,
            detail=f"Retry window active until {result.get('next_eligible_at')}",
        )
    if result.get("error") == "max_attempts_reached":
        raise HTTPException(status_code=400, detail="Max call attempts reached")

    call_queue.update_lead(lead_id, status="calling")

    def _run():
        try:
            dispatch_outbound_call(
                phone_number=result["phone_number"],
                contact_name=result["contact_name"],
                lead_id=lead_id,
                email=result.get("email", ""),
                company_name=result.get("company_name", ""),
            )
        except Exception as e:
            logger.error("Approved call failed: %s", e)
            call_queue.mark_outcome(lead_id, "failed")

    background_tasks.add_task(_run)
    return {
        "status": "calling",
        "message": f"Human approved — Ayesha will call {result['contact_name']}",
        "lead": result,
    }


@app.post("/queue/needs-human/{lead_id}")
def flag_needs_human(lead_id: str, reason: str = ""):
    lead = call_queue.mark_outcome(lead_id, "transferred", human_needed=True)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    if reason:
        call_queue.update_lead(lead_id, notes=f"{lead.get('notes', '')} | HITL: {reason}".strip(" |"))
    return {"status": "needs_human", "lead": call_queue.get_lead(lead_id)}


@app.post("/queue/outcome/{lead_id}")
def set_outcome(lead_id: str, outcome: str = Form(...)):
    """
    Manual outcome: declined | no_answer | busy | failed | completed | transferred
    Declined/no_answer → pending_approval again after CALL_RETRY_DAYS.
    """
    lead = call_queue.mark_outcome(lead_id, outcome)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    return {"status": "updated", "lead": lead}


@app.post("/call/outbound")
async def single_outbound_call(request: OutboundCallRequest, background_tasks: BackgroundTasks):
    """
    Manual one-off call (ops use). Prefer /queue/upload + /queue/approve for Excel lists.
    """
    phone = format_phone(request.lead.phone_number)
    lead_id = request.lead_id
    if not lead_id:
        created = call_queue.add_leads([{
            "phone_number": phone,
            "contact_name": request.lead.contact_name,
            "email": request.lead.email,
            "company_name": request.lead.company_name,
            "notes": request.lead.notes or "manual one-off",
        }])
        lead_id = created[0]["id"]
        call_queue.approve_lead(lead_id)
        call_queue.update_lead(lead_id, status="calling")

    background_tasks.add_task(
        dispatch_outbound_call,
        phone_number=phone,
        contact_name=request.lead.contact_name,
        lead_id=lead_id,
        email=request.lead.email,
        company_name=request.lead.company_name,
    )
    return {
        "status": "queued",
        "message": f"Ayesha will call {request.lead.contact_name} at {phone}",
        "lead_id": lead_id,
        "phone": phone,
    }


@app.post("/booking/meeting")
def create_meeting(req: BookMeetingRequest):
    """Book meeting → meet link + calendar .ics email."""
    result = book_meeting_and_email(
        customer_name=req.customer_name,
        customer_email=req.customer_email,
        customer_phone=req.customer_phone,
        when_iso=req.when_iso,
        headcount=req.headcount,
        notes=req.notes,
        amount=req.amount_pkr,
    )
    return {"status": "ok", "booking": result}


@app.post("/booking/reservation")
def create_reservation(req: BookReservationRequest):
    """Table reservation → confirmation email + Google Calendar .ics."""
    result = book_reservation_and_email(
        customer_name=req.customer_name,
        customer_email=req.customer_email,
        customer_phone=req.customer_phone,
        when_iso=req.when_iso,
        party_size=req.party_size,
        branch_or_city=req.branch_or_city,
        notes=req.notes,
    )
    return {"status": "ok", "reservation": result}


@app.post("/booking/order")
def create_order(req: PlaceOrderRequest):
    """Food order → invoice email with line items + exact total."""
    result = create_order_invoice_and_email(
        customer_name=req.customer_name,
        customer_email=req.customer_email,
        customer_phone=req.customer_phone,
        items=[i.model_dump() for i in req.items],
        notes=req.notes,
    )
    return {"status": "ok", "order": result}


@app.get("/api/orders")
def api_orders():
    return {"items": store.load_all("orders")}


@app.get("/api/live-orders")
def api_live_orders():
    """In-progress call carts — updates item-by-item while customer is ordering."""
    live = [o for o in store.load_all("live_orders") if o.get("status") == "live"]
    return {"items": live}


@app.get("/api/invoices/{invoice_id}/pdf")
def download_invoice_pdf(invoice_id: str):
    from fastapi.responses import FileResponse

    pdf_name = f"KFC_Invoice_{invoice_id}.pdf"
    path = Path(__file__).resolve().parent / "data" / "pdfs" / pdf_name
    if not path.exists():
        # try match any stored order pdf_file
        for o in store.load_all("orders"):
            if o.get("id") == invoice_id and o.get("pdf_file"):
                path = Path(__file__).resolve().parent / "data" / "pdfs" / o["pdf_file"]
                break
    if not path.exists():
        raise HTTPException(status_code=404, detail="PDF not found")
    return FileResponse(path, media_type="application/pdf", filename=path.name)


@app.get("/api/reservations")
def api_reservations():
    return {"items": store.load_all("reservations")}


@app.get("/api/meetings")
def api_meetings():
    return {"items": store.load_all("meetings")}


@app.get("/api/menu")
def api_menu():
    ind = industries.get_active()
    company = ind.get("company") or {}
    return {
        "currency": company.get("currency") or "PKR",
        "industry_id": ind.get("id"),
        "industry_name": ind.get("name"),
        "items": [
            {"id": r.get("id"), "name": r.get("name"), "unit_price": r.get("unit_price")}
            for r in (ind.get("menu") or [])
        ],
        "smtp_configured": smtp_configured(),
    }


# ── Multi-industry knowledge bases (one phone = one company) ──

@app.get("/crm/industries")
def crm_list_industries():
    items = industries.list_industries()
    active = industries.get_active()
    return {
        "active_id": active.get("id"),
        "total": len(items),
        "items": items,
        "rule": "One phone number handles one company only. Different industries need different numbers + agent_name workers.",
    }


@app.get("/crm/industries/{industry_id}")
def crm_get_industry(industry_id: str):
    item = industries.get_industry(industry_id)
    if not item:
        raise HTTPException(status_code=404, detail="Industry not found")
    return item


@app.post("/crm/industries")
def crm_create_industry(payload: dict):
    try:
        return industries.create_industry(payload or {})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/crm/industries/{industry_id}")
def crm_update_industry(industry_id: str, payload: dict):
    try:
        return industries.update_industry(industry_id, payload or {})
    except KeyError:
        raise HTTPException(status_code=404, detail="Industry not found")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/crm/industries/{industry_id}/activate")
def crm_activate_industry(industry_id: str):
    """Set which industry THIS deployment uses (KB + agent identity)."""
    try:
        item = industries.set_active(industry_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Industry not found")
    industries.sync_settings_from_industry(item)
    return {
        "status": "active",
        "industry": item,
        "note": (
            f"Active KB is '{item.get('name')}'. "
            f"Phone: {item.get('phone_number') or 'assign a unique number'}. "
            f"For a second company, use a different Telnyx number + LiveKit agent_name "
            f"('{item.get('agent_name')}') and run a separate agent worker."
        ),
    }


@app.delete("/crm/industries/{industry_id}")
def crm_delete_industry(industry_id: str):
    try:
        ok = industries.delete_industry(industry_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not ok:
        raise HTTPException(status_code=404, detail="Industry not found")
    return {"status": "deleted", "id": industry_id}


# ── CRM API (voice path unchanged) ──

@app.get("/crm/dashboard")
def crm_dashboard():
    return crm.dashboard()


@app.get("/crm/leads")
def crm_leads(status: Optional[str] = None, rating: Optional[str] = None):
    items = crm.list_leads(status=status, rating=rating)
    return {"total": len(items), "items": items}


@app.post("/crm/leads/upload")
async def crm_leads_upload(file: UploadFile = File(...)):
    """Upload Excel/CSV → CRM status Processed + call-queue pending approval."""
    result = await upload_leads_to_queue(file)
    result["imported"] = result.get("leads_loaded", 0)
    return result


@app.post("/crm/leads/{lead_id}/follow-up")
def crm_schedule_followup(lead_id: str):
    # CRM lead id may differ from queue id — try CRM first, else queue phone match
    lead = crm.schedule_follow_up(lead_id)
    if not lead:
        q = call_queue.get_lead(lead_id)
        if not q:
            raise HTTPException(status_code=404, detail="Lead not found")
        lead = crm.upsert_lead(
            phone=q.get("phone_number"),
            name=q.get("contact_name"),
            email=q.get("email"),
            company=q.get("company_name"),
            notes=q.get("notes"),
            status="follow_up",
            follow_up_at=crm.next_follow_up_date(),
            source="queue",
        )
        lead = crm.schedule_follow_up(lead["id"])
    return {"status": "ok", "lead": lead}


@app.post("/crm/leads/{lead_id}/rate")
def crm_rate_lead(lead_id: str, rating: str = Form(...), reason: str = Form("")):
    lead = crm.rate_lead(lead_id, rating, reason)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    return {"status": "ok", "lead": lead}


@app.get("/crm/calls")
def crm_calls():
    crm.finalize_open_calls()
    items = crm.list_calls()
    return {"total": len(items), "items": items}


@app.get("/crm/conversations")
def crm_conversations():
    items = crm.list_conversations()
    return {"total": len(items), "items": items}


@app.get("/crm/transcripts/{call_id}")
def crm_transcript_download(call_id: str):
    """Download script-style transcript as PDF (default) or TXT if .txt requested."""
    from fastapi.responses import FileResponse, PlainTextResponse, Response

    from services.transcript_pdf import (
        build_transcript_pdf,
        extract_email_from_transcript,
        format_script_lines,
    )

    raw = call_id
    want_txt = raw.lower().endswith(".txt")
    want_pdf = raw.lower().endswith(".pdf") or not want_txt
    cid = raw
    for suf in (".pdf", ".txt", ".PDF", ".TXT"):
        if cid.endswith(suf):
            cid = cid[: -len(suf)]
            break

    base = Path(__file__).resolve().parent / "data" / "transcripts"
    pdf_path = base / f"{cid}.pdf"
    txt_path = base / f"{cid}.txt"

    call = None
    for c in crm.list_calls(500):
        if c.get("id") == cid:
            call = c
            break
    conv = None
    for x in crm.list_conversations(500):
        if x.get("call_id") == cid:
            conv = x
            break

    transcript = (call or {}).get("transcript") or (conv or {}).get("transcript") or []
    email = (
        (conv or {}).get("email")
        or ((conv or {}).get("collected") or {}).get("email")
        or extract_email_from_transcript(transcript)
        or ""
    )
    # Backfill email into CRM if we can recover it from transcript
    if email and conv and not ((conv.get("collected") or {}).get("email") or conv.get("email")):
        crm.capture_contact(
            call_id=cid,
            lead_id=(conv or {}).get("lead_id") or (call or {}).get("lead_id"),
            phone=(call or conv or {}).get("phone") or "",
            name=(call or conv or {}).get("contact_name") or "",
            email=email,
        )

    agent_name = "Ayesha"
    company_name = "Voice Agent"
    try:
        ind = industries.get_active()
        agent_name = ind.get("agent_display_name") or agent_name
        company_name = (ind.get("company") or {}).get("short_name") or ind.get("name") or company_name
    except Exception:
        pass

    if want_txt:
        if txt_path.exists():
            return FileResponse(txt_path, media_type="text/plain", filename=txt_path.name)
        lines = format_script_lines(
            transcript,
            agent_name=agent_name,
            caller_name=(call or conv or {}).get("contact_name") or "CALLER",
        )
        body = "\n".join(lines).strip() or "No transcript lines yet."
        return PlainTextResponse(body, media_type="text/plain")

    # PDF
    if not pdf_path.exists() and transcript:
        base.mkdir(parents=True, exist_ok=True)
        pdf_path.write_bytes(
            build_transcript_pdf(
                call_id=cid,
                transcript=transcript,
                contact_name=(call or conv or {}).get("contact_name") or "",
                phone=(call or conv or {}).get("phone") or "",
                email=email,
                direction=(call or conv or {}).get("direction") or "",
                agent_name=agent_name,
                company_name=company_name,
            )
        )
        # also refresh txt
        lines = format_script_lines(
            transcript,
            agent_name=agent_name,
            caller_name=(call or conv or {}).get("contact_name") or "CALLER",
        )
        txt_path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
        crm.update_call(cid, transcript_file=pdf_path.name)
        crm.update_conversation(cid, transcript_file=pdf_path.name)

    if pdf_path.exists():
        return FileResponse(pdf_path, media_type="application/pdf", filename=pdf_path.name)
    if transcript:
        pdf_bytes = build_transcript_pdf(
            call_id=cid,
            transcript=transcript,
            contact_name=(call or conv or {}).get("contact_name") or "",
            phone=(call or conv or {}).get("phone") or "",
            email=email,
            direction=(call or conv or {}).get("direction") or "",
            agent_name=agent_name,
            company_name=company_name,
        )
        return Response(pdf_bytes, media_type="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="{cid}.pdf"'
        })
    raise HTTPException(status_code=404, detail="Transcript not found")


@app.get("/crm/settings")
def crm_get_settings():
    return crm.get_settings()


@app.put("/crm/settings")
def crm_put_settings(payload: dict):
    patch = dict(payload or {})
    # Normalize follow_up_days from comma string or list
    days = patch.get("follow_up_days")
    if isinstance(days, str):
        patch["follow_up_days"] = [x.strip().lower() for x in days.split(",") if x.strip()]
    return crm.update_settings(patch)


@app.post("/crm/privacy/purge")
def crm_privacy_purge():
    """Apply retention: remove old transcript files/JSON past data_retention_days."""
    return crm.apply_retention_policy()


@app.get("/crm/campaign")
def crm_campaign_status():
    return {
        "campaign": campaign.get_campaign(),
        "eligible": len(call_queue.eligible_for_approval()),
        "pending_approval": len(call_queue.list_leads("pending_approval")),
        "settings_dial_mode": crm.get_settings().get("campaign_dial_mode"),
    }


@app.post("/crm/campaign/start")
async def crm_campaign_start(dial_mode: Optional[str] = None):
    """
    Start campaign.
    dial_mode=manual → running flag only (still approve each lead).
    dial_mode=auto → while running, dials next eligible queue leads.
    """
    mode = dial_mode or crm.get_settings().get("campaign_dial_mode") or "manual"
    state = campaign.start(dial_mode=mode)
    return {"status": "ok", "campaign": state}


@app.post("/crm/campaign/pause")
def crm_campaign_pause():
    return {"status": "ok", "campaign": campaign.pause()}


@app.post("/crm/campaign/resume")
def crm_campaign_resume():
    return {"status": "ok", "campaign": campaign.resume()}


@app.post("/crm/campaign/stop")
def crm_campaign_stop():
    return {"status": "ok", "campaign": campaign.stop()}


_campaign_task: Optional[asyncio.Task] = None


async def _campaign_auto_dial_loop():
    """While campaign is running in auto mode, dial one eligible lead at a time."""
    while True:
        try:
            await asyncio.sleep(8)
            if not campaign.can_auto_dial():
                continue
            # Don't stack calls — skip if something already calling
            if call_queue.list_leads("calling"):
                continue
            eligible = call_queue.eligible_for_approval()
            if not eligible:
                continue
            lead = eligible[0]
            lead_id = lead["id"]
            # Auto mode treats queue as pre-approved when campaign is running
            result = call_queue.approve_lead(lead_id)
            if not result or result.get("error"):
                campaign.set_error(str((result or {}).get("error") or "approve failed"))
                continue
            call_queue.update_lead(lead_id, status="calling")
            try:
                dispatch_outbound_call(
                    phone_number=result["phone_number"],
                    contact_name=result.get("contact_name") or "guest",
                    lead_id=lead_id,
                    email=result.get("email") or "",
                    company_name=result.get("company_name") or "",
                )
                campaign.mark_dialed(lead_id)
                logger.info("Campaign auto-dialed %s (%s)", result.get("contact_name"), lead_id)
            except Exception as e:
                logger.error("Campaign dial failed: %s", e)
                call_queue.mark_outcome(lead_id, "failed")
                campaign.set_error(str(e))
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.warning("Campaign loop error: %s", e)
            await asyncio.sleep(5)


@app.on_event("startup")
async def _start_campaign_loop():
    global _campaign_task
    _campaign_task = asyncio.create_task(_campaign_auto_dial_loop())
    logger.info("Campaign auto-dial loop started")


@app.post("/crm/calls/start")
def crm_call_start(
    direction: str = Form("outbound"),
    phone: str = Form(""),
    contact_name: str = Form(""),
    lead_id: str = Form(""),
    room: str = Form(""),
):
    return crm.start_call(
        direction=direction,
        phone=phone,
        contact_name=contact_name,
        lead_id=lead_id,
        room=room,
    )


@app.post("/crm/calls/{call_id}/end")
def crm_call_end(call_id: str, status: str = Form("hung_up"), hangup_by: str = Form("caller")):
    call = crm.end_call(call_id, status=status, hangup_by=hangup_by)
    if not call:
        raise HTTPException(status_code=404, detail="Call not found")
    return call


# Backward-compatible aliases (old UI / scripts)
@app.post("/call/batch")
async def batch_upload_alias(file: UploadFile = File(...)):
    """Deprecated alias — same as /queue/upload (NO auto-call)."""
    return await upload_leads_to_queue(file)


@app.get("/leads")
def list_leads_alias():
    items = call_queue.load_queue()
    return {"total": len(items), "leads": items}


if __name__ == "__main__":
    import uvicorn

    print("=" * 60)
    print("  Voice Agent + CRM (Restaurant)")
    print(f"  Agent:  {AGENT_NAME}")
    print(f"  Trunk:  {OUTBOUND_TRUNK or 'NOT SET'}")
    print("  CRM:    http://localhost:8000/")
    print("  Ops:    http://localhost:8000/ops")
    print("  Docs:   http://localhost:8000/docs")
    print(f"  SMTP:   {'OK' if smtp_configured() else 'NOT SET'}")
    print("=" * 60)
    uvicorn.run(
        "api:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", 8000)),
        reload=False,
    )
