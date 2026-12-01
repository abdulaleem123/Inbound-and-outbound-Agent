"""
agent.py
KFC Pakistan — Human-sounding Restaurant Voice Agent (inbound + outbound)

Features:
- Natural Urdu/English conversation (not robotic)
- Meeting booking → Zoom/Google Meet link + invoice email
- Human-in-the-loop transfer
- Declined / not interested → polite close + retry rules (via API queue)

Run: python agent.py start
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
import traceback
from typing import Optional

from dotenv import load_dotenv
from livekit import api, rtc
from livekit.agents import (
    Agent,
    AgentSession,
    JobContext,
    RoomInputOptions,
    RunContext,
    WorkerOptions,
    cli,
    function_tool,
)
from livekit.agents.beta import EndCallTool
from livekit.plugins import noise_cancellation, openai

from knowledge_base import (
    DECLINED_MESSAGE_EN,
    INBOUND_GREETING_EN,
    OUTBOUND_GREETING_EN,
    RESERVATION_THANKS_EN,
)
from services.booking_email import (
    book_meeting_and_email,
    book_reservation_and_email,
    create_order_invoice_and_email,
)
from services import crm, industries, live_order
from services.call_queue import mark_outcome

load_dotenv()

logging.basicConfig(
    level=getattr(logging, os.getenv("LOG_LEVEL", "INFO")),
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)
logger = logging.getLogger("kfc.agent")


def build_faq_text(industry: Optional[dict] = None) -> str:
    return industries.faq_text(industry)


def build_fast_instructions(
    caller_number: Optional[str] = None,
    *,
    direction: str = "inbound",
    contact_name: str = "",
    lead_id: str = "",
    industry: Optional[dict] = None,
) -> str:
    """Single compact prompt used for the whole call (no mid-call swap = less lag)."""
    ind = industry or industries.get_active()
    company = ind.get("company") or {}
    agent_name = ind.get("agent_display_name") or "Agent"
    brand = company.get("short_name") or company.get("name") or ind.get("name") or "Company"
    niche = ind.get("niche") or ind.get("industry") or "general"
    supports_orders = bool(ind.get("supports_orders"))
    supports_res = bool(ind.get("supports_reservations"))
    currency = company.get("currency") or "PKR"

    order_block = ""
    if supports_orders and supports_res:
        order_block = f"""
ORDER vs RESERVATION (CRITICAL — they are DIFFERENT):
- ORDER = products/food to buy → add_order_item / place_order + PDF invoice email.
- RESERVATION = book a TABLE / appointment slot → book_reservation + calendar email.
Never mix them. If unclear, ASK clearly which one they want.
If they want BOTH, finish one fully, then ask about the other.
"""
    elif supports_orders:
        order_block = "\nYou take orders (add_order_item / place_order + invoice email). Confirm email before sending.\n"
    elif supports_res:
        order_block = "\nYou book reservations (book_reservation + calendar email). Confirm email before sending.\n"
    else:
        order_block = "\nAnswer from FAQ. Use book_meeting when they want a scheduled call. Confirm email before sending.\n"

    tools = ["request_human", "mark_declined", "end_call", "rate_lead_crm"]
    if supports_orders:
        tools = ["add_order_item", "place_order"] + tools
    if supports_res:
        tools = ["book_reservation"] + tools
    if ind.get("supports_meetings", True):
        tools = ["book_meeting"] + tools

    return f"""
{agent_name}, phone agent for {brand} ({niche}). Warm, calm, human, ENGLISH only. Never say AI.
Reply in 1–2 short sentences. Natural pace — not rushed, not robotic.
Stay strictly on this company's knowledge base. Do not invent other brands.
{order_block}
HANG UP (CRITICAL — NEVER IGNORE BYE):
If the caller says bye / goodbye / bye bye / have a nice day / take care / that's all /
talk later / I'm hanging up / thanks bye — IMMEDIATELY call the end_call tool.
Do NOT ask another question. Do NOT wait for a second bye. Do NOT stay silent.
Do NOT speak your own goodbye first — end_call speaks one short goodbye, then hangs up.
If they say bye again after you already called end_call, call end_call again right away.

=== EMAIL (ACCURATE — DON'T DROP LETTERS) ===
Before place_order / book_reservation / book_meeting:
1) Ask email once. Prefer they say the FULL email in one go (not letter-by-letter first).
2) Repeat back ONCE as a full address: "abdulaleem45 at outlook dot com — is that right?"
3) If they say NO / wrong:
   - Ask them to spell with NATO phonetics: "A for Apple, B for Ball…" (much clearer on phone).
   - CRITICAL: STAY SILENT while they spell. Do NOT jump in between letters.
   - Wait until they say "done" / "that's it" / finish the domain, THEN read the full email back once.
   - Never invent or drop a letter. If unsure about ONE letter, ask only about that letter.
4) If yes → say one short "Perfect — sending now." THEN call the tool.
   Do not go silent waiting; the send happens in the background. Max 2 confirmations — no long loops.

Tools: {", ".join(tools)}.
Outbound={direction} name={contact_name or 'guest'} lead={lead_id or 'n/a'}
Info: helpline {company.get('helpline') or 'n/a'}, {company.get('website') or 'n/a'}, {company.get('hours_en') or 'n/a'}.

MENU ({currency}):
{industries.menu_price_list_text(ind)}

FAQ:
{industries.faq_text(ind)}

Caller: {caller_number or 'Unknown'}
""".strip()


# Back-compat aliases
def build_minimal_instructions(caller_number: Optional[str] = None) -> str:
    return build_fast_instructions(caller_number)


def build_full_instructions(
    caller_number: Optional[str] = None,
    *,
    direction: str = "inbound",
    contact_name: str = "",
    lead_id: str = "",
    industry: Optional[dict] = None,
) -> str:
    return build_fast_instructions(
        caller_number,
        direction=direction,
        contact_name=contact_name,
        lead_id=lead_id,
        industry=industry,
    )


class KFCAgent(Agent):
    def __init__(
        self,
        *,
        caller_number: Optional[str] = None,
        direction: str = "inbound",
        contact_name: str = "",
        lead_id: str = "",
        minimal: bool = False,
        industry: Optional[dict] = None,
    ):
        self.caller_number = caller_number
        self.direction = direction
        self.contact_name = contact_name
        self.lead_id = lead_id
        self.industry = industry or industries.get_active()
        company = self.industry.get("company") or {}
        menu = industries.menu_as_dict(self.industry)
        greetings = self.industry.get("greetings") or {}
        brand = company.get("short_name") or company.get("name") or self.industry.get("name") or "Company"
        currency = company.get("currency") or "PKR"
        thanks = greetings.get("reservation_thanks_en") or RESERVATION_THANKS_EN

        end_call = EndCallTool(
            extra_description=(
                "REQUIRED when caller says bye, goodbye, bye bye, have a nice day, take care, "
                "that's all, talk later, or I'm hanging up. Call this tool IMMEDIATELY — "
                "do not ask questions, do not wait for a second bye, do not stay silent. "
                "This tool speaks one short goodbye then disconnects the call."
            ),
            # Tool reply = the only spoken goodbye (model should not also speak bye first)
            end_instructions=(
                f"Say exactly one short warm goodbye as {self.industry.get('agent_display_name') or 'the agent'} "
                f"from {brand}, then stop. Example: "
                f"'Bye! Thanks so much for calling {brand} — take care!' "
                "Do not ask anything else."
            ),
            delete_room=True,
        )

        @function_tool(
            description=(
                "Book a catering/corporate planning meeting. Emails calendar invite (.ics) "
                "and meet link. ONLY call after you repeated the email back and the caller confirmed it."
            )
        )
        async def book_meeting(
            context: RunContext,
            customer_name: str,
            customer_email: str,
            when_iso: str,
            headcount: int = 0,
            notes: str = "",
            amount_pkr: str = "0",
        ) -> dict:
            result = book_meeting_and_email(
                customer_name=customer_name,
                customer_email=customer_email,
                customer_phone=self.caller_number or "",
                when_iso=when_iso,
                headcount=headcount,
                notes=notes,
                amount=amount_pkr,
            )
            crm.capture_contact(
                call_id=getattr(self, "crm_call_id", None),
                lead_id=self.lead_id or None,
                phone=self.caller_number or "",
                name=customer_name,
                email=customer_email,
                meeting_booked=True,
            )
            logger.info("Meeting booked %s email_sent=%s", result.get("id"), result.get("email_sent"))
            return {
                "ok": True,
                "id": result["id"],
                "meet_link": result.get("meet_link"),
                "email_sent": result.get("email_sent"),
                "say_to_customer": (
                    f"Meeting booked. Calendar invite emailed to {customer_email}. "
                    f"Link {result.get('meet_link')}."
                ),
            }

        @function_tool(
            description=(
                "Book a dine-in TABLE reservation ONLY (not a food order). "
                "Use when they want a table for family/friends/self. "
                "Emails confirmation + Google Calendar .ics. "
                "ONLY after email is confirmed. Needs when_iso + party_size. Do NOT use for buying food."
            )
        )
        async def book_reservation(
            context: RunContext,
            customer_name: str,
            customer_email: str,
            when_iso: str,
            party_size: int = 2,
            branch_or_city: str = "",
            notes: str = "",
        ) -> dict:
            result = book_reservation_and_email(
                customer_name=customer_name,
                customer_email=customer_email,
                customer_phone=self.caller_number or "",
                when_iso=when_iso,
                party_size=party_size,
                branch_or_city=branch_or_city,
                notes=notes,
            )
            crm.capture_contact(
                call_id=getattr(self, "crm_call_id", None),
                lead_id=self.lead_id or None,
                phone=self.caller_number or "",
                name=customer_name,
                email=customer_email,
                reservation_booked=True,
            )
            logger.info("Reservation %s email_sent=%s", result.get("id"), result.get("email_sent"))
            return {
                "ok": True,
                "reservation_id": result["id"],
                "email_sent": result.get("email_sent"),
                "say_to_customer": thanks,
            }

        def _session_key(self_ref=None) -> str:
            return self.lead_id or self.caller_number or "guest"

        def _price_for(name: str, unit=None) -> float:
            if unit is not None:
                return float(unit)
            for m in menu.values():
                if m["name"].lower() == name.lower():
                    return float(m["unit_price"])
            return 0.0

        @function_tool(
            description=(
                "Add ONE order item to the live cart (buying — NOT a reservation). "
                "Frontend updates item-by-item. Call for every item before place_order. MENU prices only."
            )
        )
        async def add_order_item(
            context: RunContext,
            item_name: str,
            qty: int = 1,
            customer_name: str = "",
        ) -> dict:
            unit = _price_for(item_name)
            order = live_order.add_item(
                session_key=_session_key(),
                item_name=item_name,
                qty=qty,
                unit_price=unit,
                customer_name=customer_name or self.contact_name or "",
                customer_phone=self.caller_number or "",
                currency=currency,
            )
            logger.info("Live cart +%s x%s total=%s", item_name, qty, order.get("total"))
            return {
                "ok": True,
                "live_order_id": order["id"],
                "items": order["items"],
                "running_total": order["total"],
                "say_to_customer": (
                    f"Added {qty} {item_name}. Running total {currency} {order['total']:.2f}. "
                    "Anything else?"
                ),
            }

        @function_tool(
            description=(
                f"Finalize the ORDER and email a branded {brand} PDF invoice with line items "
                "+ exact grand total. items_json JSON array like "
                '[{"name":"Item","qty":2,"unit_price":750}]. Use MENU prices. '
                "ONLY after email is repeated back and confirmed. Prefer using items already "
                "added via add_order_item."
            )
        )
        async def place_order(
            context: RunContext,
            customer_name: str,
            customer_email: str,
            items_json: str = "[]",
            notes: str = "",
        ) -> dict:
            import json as _json

            live = live_order.get_live(_session_key())
            priced = []
            if live and live.get("items"):
                priced = [
                    {
                        "name": i["name"],
                        "qty": i["qty"],
                        "unit_price": i["unit_price"],
                    }
                    for i in live["items"]
                ]
            else:
                try:
                    items = _json.loads(items_json)
                    if not isinstance(items, list):
                        items = []
                except Exception:
                    items = []
                for it in items:
                    name = str(it.get("name") or "")
                    qty = int(it.get("qty") or 1)
                    unit = _price_for(name, it.get("unit_price", it.get("price")))
                    priced.append({"name": name, "qty": qty, "unit_price": unit})

            if live:
                live["customer_email"] = customer_email
                live["customer_name"] = customer_name
                live_order.upsert_live(live)

            result = create_order_invoice_and_email(
                customer_name=customer_name,
                customer_email=customer_email,
                customer_phone=self.caller_number or "",
                items=priced,
                notes=notes,
                currency=currency,
            )
            live_order.mark_completed(_session_key(), result["id"])
            crm.capture_contact(
                call_id=getattr(self, "crm_call_id", None),
                lead_id=self.lead_id or None,
                phone=self.caller_number or "",
                name=customer_name,
                email=customer_email,
                order_placed=True,
            )
            logger.info(
                "Order %s total=%s pdf=%s email_sent=%s",
                result.get("id"),
                result.get("total"),
                result.get("pdf_file"),
                result.get("email_sent"),
            )
            return {
                "ok": True,
                "invoice_id": result["id"],
                "total": result["total"],
                "items": result["items"],
                "pdf_file": result.get("pdf_file"),
                "email_sent": result.get("email_sent"),
                "say_to_customer": (
                    f"All set — total {currency} {result['total']:.2f}. "
                    f"PDF invoice is on its way to {customer_email}. Thanks for choosing {brand}!"
                ),
            }

        @function_tool(
            description=(
                "Bring a human teammate into the call / flag for human intervene. "
                "Use when customer asks for manager, is angry, or issue is too complex."
            )
        )
        async def request_human(context: RunContext, reason: str = "") -> dict:
            if self.lead_id:
                mark_outcome(self.lead_id, "transferred", human_needed=True)
            logger.info("Human intervene requested: %s", reason)
            return {
                "ok": True,
                "message": greetings.get("transfer_en") or "Of course — let me connect you with a teammate.",
                "note": "Tell the customer you're connecting a teammate; ops inbox is flagged.",
            }

        @function_tool(
            description=(
                "Customer declined / not interested / asked not to be called. "
                "Schedules retry later (still needs human approve). "
                "If they also said bye/goodbye/have a nice day, call end_call in the same turn."
            )
        )
        async def mark_declined(context: RunContext, reason: str = "declined") -> dict:
            if self.lead_id:
                mark_outcome(self.lead_id, "declined")
            logger.info("Call declined lead=%s reason=%s", self.lead_id, reason)
            return {
                "ok": True,
                "message": greetings.get("declined_en") or DECLINED_MESSAGE_EN,
                "retry": "Queued for human-approved retry after configured days.",
                "note": "If caller said bye, call end_call now.",
            }

        @function_tool(
            description="Mark outbound call successfully completed after helpful conversation."
        )
        async def mark_completed(context: RunContext, summary: str = "") -> dict:
            if self.lead_id:
                mark_outcome(self.lead_id, "completed")
            return {"ok": True, "summary": summary}

        @function_tool(
            description=(
                "Rate CRM lead by BUYING INTENT only. "
                "hot = placed/confirmed order, booked reservation/table, or booked meeting — NOT just sharing name/email/phone. "
                "warm = interested/friendly but no purchase or booking yet. "
                "cold = no clear interest / declined. Call once near end."
            )
        )
        async def rate_lead_crm(
            context: RunContext,
            rating: str,
            reason: str = "",
            email: str = "",
            customer_name: str = "",
        ) -> dict:
            reason_l = (reason or "").lower()
            order_placed = "order" in reason_l or "invoice" in reason_l or "buy" in reason_l
            reservation_booked = "reservation" in reason_l or "table" in reason_l
            meeting_booked = "meeting" in reason_l
            rating = crm.normalize_rating(
                rating,
                reason=reason,
                order_placed=order_placed,
                reservation_booked=reservation_booked,
                meeting_booked=meeting_booked,
            )
            lead = None
            if self.lead_id:
                if order_placed or reservation_booked or meeting_booked:
                    crm.upsert_lead(
                        id=self.lead_id,
                        order_placed=order_placed or None,
                        reservation_booked=reservation_booked or None,
                        meeting_booked=meeting_booked or None,
                        email=email or None,
                        name=customer_name or None,
                    )
                lead = crm.rate_lead(self.lead_id, rating, reason)
            if not lead:
                lead = crm.upsert_lead(
                    phone=self.caller_number or "",
                    name=customer_name or self.contact_name or "",
                    email=email,
                    rating=rating,
                    notes=reason,
                    status="completed",
                    meeting_booked=meeting_booked,
                    reservation_booked=reservation_booked,
                    order_placed=order_placed,
                    source="call",
                )
                lead = crm.rate_lead(lead["id"], rating, reason) or lead
            if getattr(self, "crm_call_id", None):
                crm.update_call(self.crm_call_id, meeting_booked=bool(lead.get("meeting_booked")))
                crm.update_conversation(
                    self.crm_call_id,
                    rating=lead.get("rating") or rating,
                    email=email or lead.get("email"),
                    meeting_booked=bool(lead.get("meeting_booked")),
                    reservation_booked=bool(lead.get("reservation_booked")),
                    order_placed=bool(lead.get("order_placed")),
                    collected={
                        "name": lead.get("name") or "",
                        "phone": lead.get("phone") or "",
                        "email": lead.get("email") or email or "",
                    },
                )
            return {"ok": True, "rating": lead.get("rating") or rating, "lead_id": lead.get("id")}

        # Always compact prompt — mid-call instruction swaps add multi-second lag
        _ = minimal
        instructions = build_fast_instructions(
            caller_number,
            direction=direction,
            contact_name=contact_name,
            lead_id=lead_id,
            industry=self.industry,
        ) + (
            f"\nCRM agent name: {self.industry.get('agent_display_name')}. "
            f"Niche: {self.industry.get('niche') or self.industry.get('industry')}. "
            f"Target: {self.industry.get('target') or ''}. "
            "Near end of call, rate_lead_crm: HOT only for real order/reservation/meeting intent — "
            "NOT for sharing contact details alone; WARM if interested; COLD if not."
        )

        tools = [end_call, request_human, mark_declined, mark_completed, rate_lead_crm]
        if self.industry.get("supports_meetings", True):
            tools.insert(1, book_meeting)
        if self.industry.get("supports_reservations"):
            tools.insert(1, book_reservation)
        if self.industry.get("supports_orders"):
            tools.insert(1, place_order)
            tools.insert(1, add_order_item)

        super().__init__(
            instructions=instructions,
            tools=tools,
        )


def build_session() -> AgentSession:
    # CRM settings can override voice; Telnyx/LiveKit restaurant path stays the same.
    from openai.types import realtime as openai_realtime

    settings = crm.get_settings()
    voice = os.getenv("REALTIME_VOICE") or settings.get("realtime_voice") or "coral"
    return AgentSession(
        llm=openai.realtime.RealtimeModel(
            model=os.getenv("REALTIME_MODEL", "gpt-realtime"),
            voice=voice,
            modalities=["audio"],
            api_key=os.getenv("OPENAI_API_KEY"),
            speed=float(os.getenv("REALTIME_SPEED", "1.0")),
            # Needed so CRM can save what the caller said
            input_audio_transcription=openai_realtime.AudioTranscription(
                model=os.getenv("TRANSCRIBE_MODEL", "gpt-4o-mini-transcribe"),
            ),
            turn_detection={
                "type": "server_vad",
                "threshold": 0.5,
                "prefix_padding_ms": 300,
                "silence_duration_ms": int(os.getenv("VAD_SILENCE_MS", "550")),
                "create_response": True,
                "interrupt_response": False,
            },
        ),
        user_away_timeout=None,
    )


def _save_transcript_file(call_id: str) -> Optional[str]:
    """Persist movie-script transcript as .txt + .pdf for CRM download."""
    from pathlib import Path

    from services.transcript_pdf import (
        build_transcript_pdf,
        extract_email_from_transcript,
        format_script_lines,
    )

    settings = crm.get_settings()
    if settings.get("store_transcripts") is False:
        logger.info("Transcript save skipped (store_transcripts=false) call=%s", call_id)
        return None

    call = None
    for c in crm.list_calls(200):
        if c.get("id") == call_id:
            call = c
            break
    if not call:
        return None

    # Pull conversation email if tools already saved it
    email = ""
    agent_name = "Ayesha"
    company_name = "Voice Agent"
    for conv in crm.list_conversations(200):
        if conv.get("call_id") == call_id:
            email = conv.get("email") or (conv.get("collected") or {}).get("email") or ""
            break
    try:
        ind = industries.get_active()
        agent_name = ind.get("agent_display_name") or agent_name
        company_name = (ind.get("company") or {}).get("short_name") or ind.get("name") or company_name
    except Exception:
        pass

    transcript = call.get("transcript") or []
    if not email:
        email = extract_email_from_transcript(transcript) or ""
        if email:
            crm.capture_contact(
                call_id=call_id,
                lead_id=call.get("lead_id") or None,
                phone=call.get("phone") or "",
                name=call.get("contact_name") or "",
                email=email,
            )

    script_lines = format_script_lines(
        transcript,
        agent_name=agent_name,
        caller_name=call.get("contact_name") or "CALLER",
    )
    text = "\n".join(script_lines).strip()
    if not text:
        return None

    out_dir = Path(__file__).resolve().parent / "data" / "transcripts"
    out_dir.mkdir(parents=True, exist_ok=True)
    txt_path = out_dir / f"{call_id}.txt"
    pdf_path = out_dir / f"{call_id}.pdf"
    txt_path.write_text(text + "\n", encoding="utf-8")
    pdf_bytes = build_transcript_pdf(
        call_id=call_id,
        transcript=transcript,
        contact_name=call.get("contact_name") or "",
        phone=call.get("phone") or "",
        email=email,
        direction=call.get("direction") or "",
        agent_name=agent_name,
        company_name=company_name,
    )
    pdf_path.write_bytes(pdf_bytes)
    crm.update_call(call_id, transcript_file=pdf_path.name, transcript_txt=txt_path.name)
    crm.update_conversation(
        call_id,
        transcript_file=pdf_path.name,
        email=email or None,
        collected={"email": email} if email else None,
    )
    return str(pdf_path)


async def dial_outbound(
    room_name: str,
    phone_number: str,
    contact_name: str,
    trunk_id: str,
) -> None:
    telnyx_user = os.getenv("TELNYX_USERNAME", "")
    caller_id = os.getenv("TELNYX_PHONE_NUMBER", "")
    lk_api = api.LiveKitAPI(
        url=os.getenv("LIVEKIT_URL"),
        api_key=os.getenv("LIVEKIT_API_KEY"),
        api_secret=os.getenv("LIVEKIT_API_SECRET"),
    )
    try:
        await lk_api.sip.create_sip_participant(
            api.CreateSIPParticipantRequest(
                room_name=room_name,
                sip_trunk_id=trunk_id,
                sip_call_to=phone_number,
                sip_number=caller_id or None,
                participant_identity=f"phone-{phone_number}",
                participant_name=contact_name,
                wait_until_answered=True,
                headers={"X-Telnyx-Username": telnyx_user} if telnyx_user else {},
            )
        )
    finally:
        await lk_api.aclose()


async def entrypoint(ctx: JobContext):
    logger.info(f"New job received - room: {ctx.room.name}")

    metadata = {}
    raw_metadata = ""
    try:
        raw_metadata = ctx.job.metadata or ""
    except Exception:
        pass

    logger.info(f"Raw JOB metadata: {raw_metadata!r}")
    if raw_metadata:
        try:
            metadata = json.loads(raw_metadata)
        except json.JSONDecodeError:
            logger.warning(f"Could not parse metadata: {raw_metadata}")

    call_direction = metadata.get("direction", "inbound")
    phone_number = metadata.get("phone_number")
    contact_name = metadata.get("contact_name", "")
    lead_id = metadata.get("lead_id", "")
    our_number = metadata.get("to_number") or metadata.get("called_number") or os.getenv(
        "TELNYX_PHONE_NUMBER", ""
    )
    industry = industries.resolve_industry(
        industry_id=metadata.get("industry_id"),
        our_number=our_number,
    )
    brand = (industry.get("company") or {}).get("short_name") or industry.get("name") or "Company"
    agent_display = industry.get("agent_display_name") or "Agent"
    greetings = industry.get("greetings") or {}
    logger.info(
        "Industry resolved: %s (%s) phone=%s agent_name=%s",
        industry.get("name"),
        industry.get("id"),
        industry.get("phone_number"),
        industry.get("agent_name"),
    )

    # CRM log — does not change Telnyx/LiveKit voice path
    crm_call = crm.start_call(
        direction=call_direction,
        phone=phone_number or "",
        contact_name=contact_name or "",
        lead_id=lead_id or "",
        room=ctx.room.name,
    )
    crm.update_call(
        crm_call["id"],
        industry_id=industry.get("id"),
        industry_name=industry.get("name"),
    )
    crm_call_id = crm_call["id"]

    try:
        await asyncio.wait_for(ctx.connect(), timeout=20.0)
        logger.info("Connected to LiveKit room")
    except asyncio.TimeoutError:
        logger.error("Timed out connecting to room")
        crm.end_call(crm_call_id, status="failed", hangup_by="system")
        return

    agent = KFCAgent(
        caller_number=phone_number,
        direction=call_direction,
        contact_name=contact_name,
        lead_id=lead_id,
        minimal=False,
        industry=industry,
    )
    agent.crm_call_id = crm_call_id
    session = build_session()
    room_opts = RoomInputOptions(
        noise_cancellation=noise_cancellation.BVCTelephony(),
    )

    # Pre-warm realtime session ASAP so first audio isn't cold-start lag
    logger.info("Pre-warming agent session...")
    await asyncio.wait_for(
        session.start(room=ctx.room, agent=agent, room_input_options=room_opts),
        timeout=30.0,
    )
    logger.info("Agent session ready")

    # ── Save live transcript into CRM (user + agent) ──
    @session.on("user_input_transcribed")
    def _on_user_transcript(ev):
        try:
            if getattr(ev, "is_final", False) and (ev.transcript or "").strip():
                crm.append_transcript(crm_call_id, "user", ev.transcript.strip())
        except Exception as e:
            logger.warning("CRM user transcript save failed: %s", e)

    @session.on("conversation_item_added")
    def _on_conversation_item(ev):
        try:
            item = getattr(ev, "item", None)
            role = getattr(item, "role", None)
            if role != "assistant":
                return
            text = (getattr(item, "text_content", None) or "").strip()
            if text:
                crm.append_transcript(crm_call_id, "assistant", text)
        except Exception as e:
            logger.warning("CRM agent transcript save failed: %s", e)

    if call_direction == "outbound":
        if not phone_number:
            logger.error("Outbound call missing phone_number!")
            return
        outbound_trunk_id = os.getenv("OUTBOUND_TRUNK_ID", "")
        if not outbound_trunk_id:
            logger.error("OUTBOUND_TRUNK_ID not set!")
            return

        outbound_g = greetings.get("outbound_en") or OUTBOUND_GREETING_EN
        first_message = (
            f"Say a short warm English hello as {agent_display} from {brand} to {contact_name or 'them'}. "
            f"One sentence like: '{outbound_g}' Then stop and listen."
        )

        logger.info(f"Dialing {phone_number}...")
        try:
            await dial_outbound(ctx.room.name, phone_number, contact_name or "guest", outbound_trunk_id)
            logger.info(f"SIP call connected to {phone_number}")
            crm.answer_call(crm_call_id)
            if lead_id:
                mark_outcome(lead_id, "answered")
        except Exception as e:
            logger.error(f"Failed to dial {phone_number}: {e}")
            crm.end_call(crm_call_id, status="failed", hangup_by="system")
            if lead_id:
                mark_outcome(lead_id, "failed")
            return
    else:
        logger.info("Waiting for caller to join the room...")
        try:
            participant = await asyncio.wait_for(ctx.wait_for_participant(), timeout=120.0)
            logger.info(f"Caller joined: {participant.identity}")
            # Prefer SIP identity phone when metadata missing
            if not phone_number and getattr(participant, "identity", ""):
                phone_number = str(participant.identity).replace("sip_", "").replace("phone-", "")
                agent.caller_number = phone_number
                crm.update_call(crm_call_id, phone=phone_number)
            crm.answer_call(crm_call_id)
        except asyncio.TimeoutError:
            logger.error("Timed out waiting for caller to join")
            crm.end_call(crm_call_id, status="failed", hangup_by="system")
            return
        inbound_g = greetings.get("inbound_en") or INBOUND_GREETING_EN
        ask_bits = []
        if industry.get("supports_orders"):
            ask_bits.append("a food/product ORDER")
        if industry.get("supports_reservations"):
            ask_bits.append("a TABLE/reservation")
        ask_line = (
            "Ask clearly whether they want " + " or ".join(ask_bits) + " — these are different. "
            if len(ask_bits) >= 2
            else "Ask how you can help using this company's services. "
        )
        first_message = (
            f"Say a short warm English hello as {agent_display} from {brand}. "
            f"{ask_line}"
            f"Vibe like: '{inbound_g}' Then stop and listen."
        )

    logger.info("Speaking greeting...")
    t0 = time.monotonic()
    try:
        speech = session.generate_reply(instructions=first_message)
        await asyncio.wait_for(speech, timeout=8.0)
        logger.info(f"Greeting spoken in {time.monotonic() - t0:.1f}s")
    except Exception as e:
        logger.error(f"Greeting error: {e}")

    def _finalize_crm(hangup_by: str = "caller"):
        try:
            crm.end_call(crm_call_id, status="hung_up", hangup_by=hangup_by)
        except Exception as e:
            logger.warning("CRM end_call failed: %s", e)
        try:
            path = _save_transcript_file(crm_call_id)
            if path:
                logger.info("Transcript saved: %s", path)
        except Exception as e:
            logger.warning("Transcript file save failed: %s", e)

    @ctx.room.on("participant_disconnected")
    def on_disconnected(participant: rtc.RemoteParticipant):
        logger.info(f"Participant left: {participant.identity}")
        _finalize_crm("caller")

    @session.on("close")
    def on_session_close(ev):
        logger.info("Agent session closed — finalizing CRM duration/transcript")
        _finalize_crm("agent")

    logger.info("%s Voice Agent is live! CRM call=%s industry=%s", brand, crm_call_id, industry.get("id"))


if __name__ == "__main__":
    industries.ensure_seeded()
    active = industries.get_active()
    print("=" * 60)
    print(f"  {active.get('name')} — Voice Agent ({active.get('agent_display_name')})")
    print(f"  Industry: {active.get('industry')} | Phone: {active.get('phone_number') or 'unset'}")
    print("  Multi-KB: one number = one company | Inbound + Outbound")
    print("=" * 60)
    print(f"  LiveKit URL: {os.getenv('LIVEKIT_URL', 'NOT SET')}")

    is_dev = "dev" in sys.argv
    if is_dev:
        print("  Mode: DEV")
        print("=" * 60)
        cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint))
    else:
        name = os.getenv("AGENT_NAME") or active.get("agent_name") or "slic-faq-agent"
        print(f"  Agent Name: {name}")
        print(f"  Industry ID: {active.get('id')}")
        print("  Mode: PRODUCTION")
        print("=" * 60)
        cli.run_app(
            WorkerOptions(
                entrypoint_fnc=entrypoint,
                agent_name=name,
            )
        )
