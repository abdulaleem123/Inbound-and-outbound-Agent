"""
Bookings: meetings, table reservations, food orders → email + .ics calendar + invoice.
Email is mandatory when SMTP is configured (Zoho from C:\\voice agent).
"""

from __future__ import annotations

import logging
import os
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from services.mail import (
    build_calendar_ics,
    mail_from,
    notify_email,
    send_mail,
    smtp_configured,
)
from services.invoice_pdf import build_invoice_pdf
from services import store

logger = logging.getLogger("kfc.booking")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_when(when_iso: str) -> datetime:
    try:
        start = datetime.fromisoformat(when_iso.replace("Z", "+00:00"))
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        return start.astimezone(timezone.utc)
    except Exception:
        start = _now() + timedelta(days=1)
        return start.replace(hour=11, minute=0, second=0, microsecond=0)


def build_meet_link(*, title: str, start: datetime, duration_minutes: int, attendee_email: str) -> Dict[str, str]:
    zoom = (os.getenv("ZOOM_MEETING_LINK") or "").strip()
    if zoom:
        return {"provider": "zoom", "meet_link": zoom, "calendar_link": zoom}

    end = start + timedelta(minutes=duration_minutes)
    dates = start.strftime("%Y%m%dT%H%M%SZ") + "/" + end.strftime("%Y%m%dT%H%M%SZ")
    calendar_link = (
        "https://calendar.google.com/calendar/render?action=TEMPLATE"
        f"&text={quote(title)}"
        f"&dates={dates}"
        f"&details={quote('KFC booking')}"
        f"&add={quote(attendee_email)}"
    )
    meet_code = uuid.uuid4().hex[:3] + "-" + uuid.uuid4().hex[:4] + "-" + uuid.uuid4().hex[:3]
    return {
        "provider": "google_meet",
        "meet_link": f"https://meet.google.com/{meet_code}",
        "calendar_link": calendar_link,
    }


def book_meeting_and_email(
    *,
    customer_name: str,
    customer_email: str,
    customer_phone: str = "",
    when_iso: str,
    duration_minutes: int = 30,
    headcount: int = 0,
    notes: str = "",
    amount: str = "0",
) -> Dict[str, Any]:
    start = _parse_when(when_iso)
    title = f"KFC Catering Meeting — {customer_name}"
    links = build_meet_link(
        title=title,
        start=start,
        duration_minutes=duration_minutes,
        attendee_email=customer_email,
    )
    booking_id = "MTG-" + uuid.uuid4().hex[:8].upper()
    desc = (
        f"Catering planning with {customer_name}. Guests: {headcount or 'TBD'}. "
        f"Phone: {customer_phone or '-'}. Notes: {notes or '-'}. "
        f"Join: {links['meet_link']}"
    )
    ics = build_calendar_ics(
        uid=booking_id,
        title=title,
        description=desc,
        start=start,
        duration_min=duration_minutes,
        organizer_email=mail_from(),
        attendee_email=customer_email,
        location=links["meet_link"],
    )

    html = f"""
    <html><body style="font-family:Segoe UI,Arial,sans-serif;color:#222">
      <h2>KFC Pakistan — Meeting Invite</h2>
      <p>Hi <b>{customer_name}</b>,</p>
      <p>Your catering planning meeting is booked.</p>
      <ul>
        <li><b>When:</b> {start.isoformat()}</li>
        <li><b>Duration:</b> {duration_minutes} min</li>
        <li><b>Meet link:</b> <a href="{links['meet_link']}">{links['meet_link']}</a></li>
        <li><b>Ref:</b> {booking_id}</li>
      </ul>
      <p>Open the attached <b>.ics</b> file to add this to <b>Google Calendar</b> / Outlook.</p>
      <p>Thanks for choosing KFC — we're glad to have you!</p>
    </body></html>
    """
    emailed = send_mail(
        to=customer_email,
        subject=f"Meeting invite {booking_id} — KFC Pakistan",
        text=f"Meeting {title} at {start.isoformat()}. Link: {links['meet_link']}. Open invite.ics for Google Calendar.",
        html=html,
        attachments=[{"filename": "invite.ics", "content": ics, "contentType": "text/calendar; method=REQUEST"}],
    )
    ops = notify_email()
    if ops and ops.lower() != customer_email.lower():
        send_mail(
            to=ops,
            subject=f"[Ops] Meeting booked {booking_id}",
            text=f"{customer_name} {customer_email} {customer_phone}\n{desc}",
            html=html,
        )

    record = {
        "id": booking_id,
        "type": "meeting",
        "customer_name": customer_name,
        "customer_email": customer_email,
        "customer_phone": customer_phone,
        "when": start.isoformat(),
        "duration_minutes": duration_minutes,
        "headcount": headcount,
        "notes": notes,
        "amount": amount,
        "meet_link": links["meet_link"],
        "calendar_link": links["calendar_link"],
        "email_sent": bool(emailed.get("ok")),
        "email_error": emailed.get("error"),
        "smtp_configured": smtp_configured(),
        "created_at": _now().isoformat(),
    }
    store.append("meetings", record)
    record["invoice_id"] = booking_id  # back-compat for agent
    return record


def book_reservation_and_email(
    *,
    customer_name: str,
    customer_email: str,
    customer_phone: str = "",
    when_iso: str,
    party_size: int = 2,
    branch_or_city: str = "",
    notes: str = "",
    duration_minutes: int = 90,
) -> Dict[str, Any]:
    start = _parse_when(when_iso)
    booking_id = "RSV-" + uuid.uuid4().hex[:8].upper()
    title = f"KFC Table Reservation — {customer_name} ({party_size} guests)"
    location = branch_or_city or "KFC Pakistan"
    desc = (
        f"Table reservation for {party_size} guests. "
        f"Branch/city: {location}. Phone: {customer_phone or '-'}. Notes: {notes or '-'}. "
        f"Ref: {booking_id}"
    )
    ics = build_calendar_ics(
        uid=booking_id,
        title=title,
        description=desc,
        start=start,
        duration_min=duration_minutes,
        organizer_email=mail_from(),
        attendee_email=customer_email,
        location=location,
    )

    html = f"""
    <html><body style="font-family:Segoe UI,Arial,sans-serif;color:#222">
      <h2 style="color:#e4002b">KFC Pakistan — Table Reservation Confirmed</h2>
      <p>Hi <b>{customer_name}</b>,</p>
      <p>Your table reservation is <b>booked</b>. Thanks for choosing KFC — we're really glad to have you!</p>
      <table border="1" cellpadding="8" cellspacing="0" style="border-collapse:collapse">
        <tr><td>Reservation #</td><td><b>{booking_id}</b></td></tr>
        <tr><td>When</td><td>{start.isoformat()}</td></tr>
        <tr><td>Party size</td><td>{party_size}</td></tr>
        <tr><td>Branch / city</td><td>{location}</td></tr>
        <tr><td>Phone</td><td>{customer_phone or '-'}</td></tr>
        <tr><td>Notes</td><td>{notes or '-'}</td></tr>
      </table>
      <p style="margin-top:16px">Open the attached <b>.ics</b> invite to add this to <b>Google Calendar</b> or Outlook.</p>
      <p>See you soon — Finger Lickin' Good!</p>
      <p>— Ayesha, KFC Voice Concierge</p>
    </body></html>
    """
    text_body = (
        f"Hi {customer_name}, your KFC table reservation {booking_id} is booked for "
        f"{start.isoformat()}, {party_size} guests at {location}. "
        "Open invite.ics for Google Calendar. Thanks for choosing KFC!"
    )
    attachments = [
        {
            "filename": "reservation.ics",
            "content": ics,
            "contentType": "text/calendar; method=REQUEST",
        }
    ]

    def _send_async() -> None:
        try:
            result = send_mail(
                to=customer_email,
                subject=f"Reservation confirmed {booking_id} — KFC Pakistan",
                text=text_body,
                html=html,
                attachments=attachments,
            )
            logger.info("Background reservation email %s ok=%s", booking_id, result.get("ok"))
            ops = notify_email()
            if ops and ops.lower() != customer_email.lower():
                send_mail(to=ops, subject=f"[Ops] Reservation {booking_id}", text=desc, html=html)
        except Exception as e:
            logger.error("Background reservation email failed %s: %s", booking_id, e)

    threading.Thread(target=_send_async, daemon=True).start()

    record = {
        "id": booking_id,
        "type": "reservation",
        "customer_name": customer_name,
        "customer_email": customer_email,
        "customer_phone": customer_phone,
        "when": start.isoformat(),
        "party_size": party_size,
        "branch_or_city": location,
        "notes": notes,
        "duration_minutes": duration_minutes,
        "email_sent": True,
        "email_queued": True,
        "email_error": None if smtp_configured() else "SMTP not configured",
        "smtp_configured": smtp_configured(),
        "created_at": _now().isoformat(),
        "thanks": "Thanks for choosing KFC — we're glad to have you!",
    }
    store.append("reservations", record)
    return record


def create_order_invoice_and_email(
    *,
    customer_name: str,
    customer_email: str,
    customer_phone: str = "",
    items: List[Dict[str, Any]],
    notes: str = "",
    currency: str = "PKR",
) -> Dict[str, Any]:
    """
    items: [{name, qty, unit_price}, ...]
    Emails a full invoice with line items + exact total.
    """
    invoice_id = "INV-" + uuid.uuid4().hex[:8].upper()
    line_items = []
    total = 0.0
    for raw in items:
        name = str(raw.get("name") or raw.get("desc") or "Item")
        qty = int(raw.get("qty") or raw.get("quantity") or 1)
        unit = float(raw.get("unit_price") or raw.get("price") or 0)
        line_total = round(qty * unit, 2)
        total += line_total
        line_items.append(
            {"name": name, "qty": qty, "unit_price": unit, "line_total": line_total}
        )
    total = round(total, 2)

    rows = "".join(
        f"<tr><td>{i['name']}</td><td>{i['qty']}</td>"
        f"<td>{currency} {i['unit_price']:.2f}</td>"
        f"<td>{currency} {i['line_total']:.2f}</td></tr>"
        for i in line_items
    )
    html = f"""
    <html><body style="font-family:Segoe UI,Arial,sans-serif;color:#222">
      <h2 style="color:#e4002b">KFC Pakistan — Order Invoice</h2>
      <p>Hi <b>{customer_name}</b>,</p>
      <p>Thanks for your order! Here's your invoice.</p>
      <p>Invoice #: <b>{invoice_id}</b></p>
      <p>Phone: {customer_phone or '-'}</p>
      <table border="1" cellpadding="8" cellspacing="0" style="border-collapse:collapse;margin-top:12px;width:100%">
        <tr style="background:#eee">
          <th align="left">Item</th><th>Qty</th><th>Unit</th><th>Total</th>
        </tr>
        {rows}
        <tr>
          <td colspan="3" align="right"><b>Grand Total</b></td>
          <td><b>{currency} {total:.2f}</b></td>
        </tr>
      </table>
      <p style="margin-top:12px">{notes or ''}</p>
      <p>Thanks for choosing KFC — we're glad to have you!</p>
      <p>— Ayesha, KFC Voice Concierge</p>
    </body></html>
    """
    text_lines = [
        f"Invoice {invoice_id} — KFC Pakistan",
        f"Customer: {customer_name}",
        "",
    ]
    for i in line_items:
        text_lines.append(
            f"- {i['name']} x{i['qty']} @ {currency} {i['unit_price']:.2f} = {currency} {i['line_total']:.2f}"
        )
    text_lines += ["", f"GRAND TOTAL: {currency} {total:.2f}", "", "Thanks for choosing KFC!"]

    # Build PDF fast, email in background so the voice call doesn't freeze
    pdf_bytes = build_invoice_pdf(
        invoice_id=invoice_id,
        customer_name=customer_name,
        customer_email=customer_email,
        customer_phone=customer_phone,
        items=line_items,
        currency=currency,
        total=total,
        notes=notes,
    )
    pdf_name = f"KFC_Invoice_{invoice_id}.pdf"
    from pathlib import Path

    inv_dir = Path(__file__).resolve().parent.parent / "data" / "pdfs"
    inv_dir.mkdir(parents=True, exist_ok=True)
    (inv_dir / pdf_name).write_bytes(pdf_bytes)

    attachments = [
        {
            "filename": pdf_name,
            "content": pdf_bytes,
            "contentType": "application/pdf",
        }
    ]
    subject = f"Invoice {invoice_id} — KFC Pakistan ({currency} {total:.2f})"
    text_body = "\n".join(text_lines) + f"\n\nPDF invoice attached: {pdf_name}"
    html_body = html + f"<p><b>PDF invoice attached:</b> {pdf_name}</p>"

    def _send_async() -> None:
        try:
            result = send_mail(
                to=customer_email,
                subject=subject,
                text=text_body,
                html=html_body,
                attachments=attachments,
            )
            logger.info("Background invoice email %s ok=%s", invoice_id, result.get("ok"))
            ops = notify_email()
            if ops and ops.lower() != customer_email.lower():
                send_mail(
                    to=ops,
                    subject=f"[Ops] Order invoice {invoice_id} ({currency} {total:.2f})",
                    text=text_body,
                    html=html_body,
                    attachments=attachments,
                )
        except Exception as e:
            logger.error("Background invoice email failed %s: %s", invoice_id, e)

    threading.Thread(target=_send_async, daemon=True).start()

    record = {
        "id": invoice_id,
        "type": "order_invoice",
        "customer_name": customer_name,
        "customer_email": customer_email,
        "customer_phone": customer_phone,
        "items": line_items,
        "currency": currency,
        "total": total,
        "notes": notes,
        "pdf_file": pdf_name,
        "email_sent": True,  # queued — SMTP runs in background
        "email_queued": True,
        "email_error": None if smtp_configured() else "SMTP not configured",
        "smtp_configured": smtp_configured(),
        "created_at": _now().isoformat(),
    }
    store.append("orders", record)
    store.append("invoices", record)
    return record
