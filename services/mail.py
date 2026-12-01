"""
SMTP + calendar (.ics) email — ported from C:\\voice agent mail.ts patterns.
Supports SMTP_PASS or SMTP_PASSWORD. Email is required for bookings/orders.
"""

from __future__ import annotations

import logging
import os
import smtplib
import ssl
from email import encoders
from email.mime.application import MIMEApplication
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any, Dict, List, Optional, Union

logger = logging.getLogger("kfc.mail")


def smtp_configured() -> bool:
    host = (os.getenv("SMTP_HOST") or "").strip()
    user = (os.getenv("SMTP_USER") or "").strip()
    password = (os.getenv("SMTP_PASS") or os.getenv("SMTP_PASSWORD") or "").strip()
    return bool(host and user and password)


def mail_from() -> str:
    return (
        (os.getenv("SMTP_FROM") or "").strip()
        or (os.getenv("SMTP_USER") or "").strip()
        or "noreply@kfc.local"
    )


def notify_email() -> str:
    return (
        (os.getenv("NOTIFY_EMAIL") or "").strip()
        or (os.getenv("OPS_EMAIL") or "").strip()
        or (os.getenv("SMTP_USER") or "").strip()
    )


def _ics_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def to_ics_date(dt) -> str:
    return dt.strftime("%Y%m%dT%H%M%SZ")


def build_calendar_ics(
    *,
    uid: str,
    title: str,
    description: str,
    start,  # datetime UTC
    duration_min: int,
    organizer_email: str,
    attendee_email: str,
    location: str = "",
) -> str:
    """Google Calendar / Outlook compatible METHOD:REQUEST invite."""
    from datetime import timedelta

    end = start + timedelta(minutes=duration_min)
    stamp = to_ics_date(start)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//KFC Voice Agent//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:REQUEST",
        "BEGIN:VEVENT",
        f"UID:{uid}@kfc-voice",
        f"DTSTAMP:{stamp}",
        f"DTSTART:{to_ics_date(start)}",
        f"DTEND:{to_ics_date(end)}",
        f"SUMMARY:{_ics_escape(title)}",
        f"DESCRIPTION:{_ics_escape(description)}",
    ]
    if location:
        lines.append(f"LOCATION:{_ics_escape(location)}")
    lines.extend(
        [
            f"ORGANIZER;CN=KFC Pakistan:mailto:{organizer_email}",
            f"ATTENDEE;CN=Guest;RSVP=TRUE:mailto:{attendee_email}",
            "STATUS:CONFIRMED",
            "SEQUENCE:0",
            "END:VEVENT",
            "END:VCALENDAR",
        ]
    )
    return "\r\n".join(lines)


def send_mail(
    *,
    to: Union[str, List[str]],
    subject: str,
    text: str,
    html: Optional[str] = None,
    attachments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    if not smtp_configured():
        logger.error("SMTP not configured — email NOT sent: %s", subject)
        return {"ok": False, "skipped": True, "error": "SMTP not configured"}

    recipients = [t for t in (to if isinstance(to, list) else [to]) if t]
    if not recipients:
        return {"ok": False, "skipped": True, "error": "No recipient"}

    host = os.getenv("SMTP_HOST", "").strip()
    port = int(os.getenv("SMTP_PORT", "587"))
    user = os.getenv("SMTP_USER", "").strip()
    password = (os.getenv("SMTP_PASS") or os.getenv("SMTP_PASSWORD") or "").strip()
    secure = (os.getenv("SMTP_SECURE", "").lower() == "true") or port == 465
    from_addr = mail_from()

    msg = MIMEMultipart("mixed")
    msg["Subject"] = subject
    msg["From"] = f"KFC Voice Agent <{from_addr}>"
    msg["To"] = ", ".join(recipients)

    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(text, "plain", "utf-8"))
    if html:
        alt.attach(MIMEText(html, "html", "utf-8"))
    msg.attach(alt)

    for att in attachments or []:
        content = att.get("content", b"")
        if isinstance(content, str):
            content = content.encode("utf-8")
        filename = att.get("filename") or "attachment"
        ctype = att.get("contentType") or "application/octet-stream"

        if filename.lower().endswith(".pdf") or "pdf" in ctype:
            part = MIMEApplication(content, _subtype="pdf")
            part.add_header("Content-Disposition", "attachment", filename=filename)
        elif filename.lower().endswith(".ics") or "calendar" in ctype:
            part = MIMEBase("text", "calendar", method="REQUEST")
            part.set_payload(content)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", "attachment", filename=filename)
            part.add_header("Content-Class", "urn:content-classes:calendarmessage")
        else:
            part = MIMEBase("application", "octet-stream")
            part.set_payload(content)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", "attachment", filename=filename)
            part.add_header("Content-Type", ctype)
        msg.attach(part)

    try:
        if secure:
            context = ssl.create_default_context()
            with smtplib.SMTP_SSL(host, port, timeout=45, context=context) as server:
                server.login(user, password)
                server.sendmail(from_addr, recipients, msg.as_string())
        else:
            with smtplib.SMTP(host, port, timeout=45) as server:
                server.ehlo()
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
                server.login(user, password)
                server.sendmail(from_addr, recipients, msg.as_string())
        logger.info("Email sent to %s subject=%s", recipients, subject)
        return {"ok": True, "to": recipients}
    except Exception as e:
        logger.error("Email send failed: %s", e)
        return {"ok": False, "error": str(e)}
