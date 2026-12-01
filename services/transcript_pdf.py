"""Call transcript PDF — movie-script style, one speaker turn per line."""

from __future__ import annotations

import io
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

INK = colors.Color(0.12, 0.14, 0.2)
MUTED = colors.Color(0.4, 0.45, 0.55)
ACCENT = colors.Color(0.23, 0.51, 0.96)
LINE = colors.Color(0.85, 0.88, 0.93)


def _speaker_label(role: str) -> str:
    r = (role or "").lower().strip()
    if r in ("assistant", "agent", "ai"):
        return "AGENT"
    if r in ("user", "caller", "customer", "human"):
        return "CALLER"
    return (role or "UNKNOWN").upper()


def _clean_text(text: str) -> str:
    t = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    t = t.replace("\\n", "\n")
    t = re.sub(r"[ \t]+", " ", t)
    return t.strip()


def format_script_lines(
    transcript: List[Dict[str, Any]],
    *,
    agent_name: str = "AGENT",
    caller_name: str = "CALLER",
) -> List[str]:
    """One turn per block, movie-script style."""
    lines: List[str] = []
    for t in transcript or []:
        role = _speaker_label(t.get("role") or "")
        label = agent_name.upper() if role == "AGENT" else (
            caller_name.upper() if role == "CALLER" else role
        )
        body = _clean_text(t.get("text") or "")
        if not body:
            continue
        at = (t.get("at") or "")[:19].replace("T", " ")
        header = f"{label}:"
        if at:
            header = f"{label}  [{at}]:"
        lines.append(header)
        for para in body.split("\n"):
            para = para.strip()
            if para:
                lines.append(f"    {para}")
        lines.append("")  # blank line between turns
    return lines


def build_transcript_pdf(
    *,
    call_id: str,
    transcript: List[Dict[str, Any]],
    contact_name: str = "",
    phone: str = "",
    email: str = "",
    direction: str = "",
    agent_name: str = "Ayesha",
    company_name: str = "Voice Agent",
) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    left = 18 * mm
    right = w - 18 * mm
    width = right - left

    def header(page_no: int) -> float:
        c.setFillColor(ACCENT)
        c.rect(0, h - 28 * mm, w, 28 * mm, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 16)
        c.drawString(left, h - 14 * mm, f"{company_name} — Call Transcript")
        c.setFont("Helvetica", 9)
        c.drawString(left, h - 21 * mm, f"Call {call_id} · page {page_no}")
        c.drawRightString(right, h - 14 * mm, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
        y = h - 38 * mm
        c.setFillColor(INK)
        c.setFont("Helvetica", 10)
        meta = [
            f"Direction: {direction or '-'}",
            f"Caller: {contact_name or '-'} · {phone or '-'}",
            f"Email: {email or '-'}",
            f"Agent: {agent_name}",
        ]
        for m in meta:
            c.drawString(left, y, m)
            y -= 5 * mm
        y -= 2 * mm
        c.setStrokeColor(LINE)
        c.setLineWidth(0.6)
        c.line(left, y, right, y)
        return y - 8 * mm

    caller_label = (contact_name or "CALLER").strip() or "CALLER"
    script = format_script_lines(
        transcript,
        agent_name=agent_name or "AGENT",
        caller_name=caller_label,
    )
    if not script:
        script = ["(No transcript lines recorded for this call.)", ""]

    page = 1
    y = header(page)
    c.setFont("Helvetica", 10)

    def wrap(text: str, max_chars: int = 95) -> List[str]:
        words = text.split(" ")
        out: List[str] = []
        cur = ""
        for word in words:
            trial = (cur + " " + word).strip()
            if len(trial) <= max_chars:
                cur = trial
            else:
                if cur:
                    out.append(cur)
                cur = word
        if cur:
            out.append(cur)
        return out or [""]

    for raw in script:
        is_speaker = bool(re.match(r"^[A-Z0-9 ._\-]{1,40}\s*(\[[^\]]+\])?:$", raw.strip())) or (
            raw.strip().endswith(":") and not raw.startswith(" ")
        )
        chunks = wrap(raw) if raw else [""]
        for chunk in chunks:
            if y < 20 * mm:
                c.showPage()
                page += 1
                y = header(page)
                c.setFont("Helvetica", 10)
            if is_speaker and chunk == chunks[0]:
                c.setFillColor(ACCENT)
                c.setFont("Helvetica-Bold", 10)
            elif not chunk.strip():
                c.setFillColor(INK)
                c.setFont("Helvetica", 10)
            else:
                c.setFillColor(INK)
                c.setFont("Helvetica", 10)
            c.drawString(left, y, chunk[:120])
            y -= 5.2 * mm
            is_speaker = False

    c.save()
    return buf.getvalue()


def extract_email_from_transcript(transcript: List[Dict[str, Any]]) -> Optional[str]:
    """Best-effort email pull from spoken/typed transcript lines."""
    pat = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
    # Prefer later user lines (where they usually give email)
    for t in reversed(transcript or []):
        text = _clean_text(t.get("text") or "")
        # spoken form: name at gmail dot com
        spoken = re.search(
            r"([A-Za-z0-9._%+\-]+)\s+at\s+([A-Za-z0-9.\-]+)\s+dot\s+([A-Za-z]{2,})",
            text,
            re.I,
        )
        if spoken:
            return f"{spoken.group(1)}@{spoken.group(2)}.{spoken.group(3)}".lower()
        m = pat.search(text.replace(" ", ""))
        if m:
            return m.group(0).lower()
        m = pat.search(text)
        if m:
            return m.group(0).lower()
    return None
