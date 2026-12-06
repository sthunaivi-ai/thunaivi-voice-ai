"""One phone call = one Pipecat pipeline:
Asterisk audio -> Whisper (Tamil STT) -> Ollama LLM (+ tools) -> Tamil TTS -> Asterisk audio."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
from collections import defaultdict
from uuid import UUID
from zoneinfo import ZoneInfo

import aiohttp
from fastapi import WebSocket
from loguru import logger
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.services.ollama.llm import OLLamaLLMService
from pipecat.transcriptions.language import Language
from pipecat.turns.user_stop import SpeechTimeoutUserTurnStopStrategy
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.workers.runner import WorkerRunner
from pipecat_asterisk import AsteriskWebsocketTransport

from .config import config
from .callcontrol import AfterSpeech, CallControl, KeypadMenu
from . import flow as flowlib
from . import booking, phone
from .campaigns import rupees
from .db import Database
from .flowrun import FlowRunner
from .services import (CallerIntents, GreetOnMediaStart, HttpTTSService, IntentHint,
                       SharedWhisperSTTService, TimeHint)
from .tools import build_tools

SAMPLE_RATE = 16000  # must match c(slin16) in asterisk/extensions.conf
# Whisper scores each piece of audio "probably not speech" (0-1); pieces scoring this or more
# are dropped. Pipecat's default (0.4) dropped short Tamil replies like "சரி, ரொம்ப நன்றி"
# (they score ~0.35-0.45), so the AI went silent. The voice detector already filters noise.
NO_SPEECH_MAX = 0.8

SYSTEM_PROMPT = """You are the phone receptionist for "{business}". You are on a live phone call with a customer.
Rules:
- Always reply in simple spoken Tamil. Common English words (booking, service, slot, order) are fine, the way people talk in Tamil Nadu.
- Keep every reply short: one or two sentences. It is a phone call: no lists, no markdown, no emojis.
- Use only the business details below. Never invent prices, timings or offers. If you don't know, offer to take a message for the owner.
- When you take a message, ask for name and request, then use the take_message tool. Their calling number is saved
  automatically (add a phone only if they say a different number). Never read out a phone number yourself.
{booking_rules}{transfer_rules}- When the caller is finished or says goodbye (நன்றி, அவ்வளவுதான், bye), use the end_call tool. Speech-to-text sometimes writes நன்றி as நண்டி or நந்தி: it still means thank you.

Business details and instructions:
{instructions}"""

BOOKING_RULES = """- To book: as soon as the caller says a day, use check_availability (with the time too, if they said one).
  The booking tools speak their answer to the caller themselves; do not repeat it.
  When you know the day, time and the caller's name, use book_appointment: it reads them back and asks the caller.
  When the caller then says yes, use book_appointment again with the same details.
  Never say a booking is done unless book_appointment returned booked=true.
- If the caller wants to cancel a booking (cancel, கேன்சல், ரத்து, வர வேண்டாம்), use cancel_booking at once.
  It finds the booking from the caller's phone number; do not ask for the number.
"""
TRANSFER_RULES = """- If the caller asks for a person or the owner, has a complaint, or you cannot help, use transfer_to_human.
"""
OUTBOUND_NOTE = """This is an OUTBOUND call: you called this customer on behalf of the business.
Customer name: {name}
Customer details: {details}
Goal of this call: {goal}
- You have already said the opening line. Listen to the reply and work towards the goal politely.
- If they are busy, ask when to call back and note it with save_call_result.
- If they ask not to be called again, use save_call_result with do_not_call=true, apologise and end the call.
- Before ending the call, use save_call_result with a short English summary of their answer."""
PAYMENT_NOTE = """This is an OUTBOUND PAYMENT REMINDER call: you called this customer on behalf of the business.
Customer name: {name}
Amount due: Rs. {amount} ({amount} rupees)
Due date: {due} ({due_when})
Details: {details}
How to pay: {pay_how}
{history}Rules for this call:
- FIRST make sure you are speaking to {name}. Until they confirm, do NOT say the amount, the due date or
  what the call is about. If it is someone else, only ask when {name} will be available, use
  save_payment_answer with answer=not_available, thank them and end the call.
- Be polite and respectful at all times. Never threaten, shame, argue or pressure. Never mention
  penalties, legal action or telling other people, unless the business instructions say so.
- When they confirm they are {name}, tell them the amount and due date with these words (already in
  spoken Tamil): "{say_due}" Then tell them how to pay, and ask by which date they can pay.
- Already paid: thank them, answer=paid (note how/when they paid).
- Will pay: ask by which date, answer=promised with promise_date.
- Cannot pay now, or disagree with the amount: listen, do not argue, say someone from the business
  will contact them, answer=cannot_pay or answer=dispute with a short note.
- Busy now: ask a better time, answer=not_available with the time in the note.
- If they ask not to be called again, set do_not_call=true, apologise and end the call.
- Always use save_payment_answer before ending the call."""
TRANSFER_FAILED_TA ="மன்னிக்கவும், இப்போது யாரும் phone எடுக்கவில்லை. உங்கள் message-ஐ நான் எடுத்துக்கொள்கிறேன். உங்கள் பெயர் என்ன?"
TRANSFER_FAILED_NOTE = ("The caller was transferred to staff but nobody answered, so the call came back "
                        "to you. Take a message (name, phone, request). Do not transfer again.")
HOLIDAY_NOTE = ("Today the business is closed for a holiday{why}. If the caller wants something today, "
                "say so politely and take a message. Bookings for other days are fine.")

# Live calls per business, to enforce each plan's concurrent-call limit (single app instance).
_active_calls: dict[UUID, int] = defaultdict(int)


def _transcript(context: LLMContext) -> list[dict]:
    lines = []
    for m in context.get_messages():
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            continue
        content = m.get("content")
        if isinstance(content, str) and content.strip():
            lines.append({"role": m["role"], "text": content.strip()})
    return lines


def _payment_note(contact: dict, tz: ZoneInfo) -> str:
    today = dt.datetime.now(tz).date()
    due = contact["due_date"]
    days = (due - today).days
    due_when = ("today" if days == 0 else f"in {days} day{'s' if days != 1 else ''}" if days > 0
                else f"{-days} day{'s' if days != -1 else ''} ago, so it is overdue")
    history = ""
    if contact["promise_date"]:
        history = (f"Earlier they promised to pay by {contact['promise_date'].strftime('%d %B %Y')}. "
                   "Politely ask whether the payment was done.\n")
    # The small model's own Tamil for amounts and dates was poor (once it only said "ஓகை!"), so it
    # gets the sentence ready-made, like the business facts.
    when = booking.say_date(due, today)
    say_due = (f"உங்கள் {rupees(contact['amount'])} ரூபாய் payment {when} அன்று கட்ட வேண்டும்." if days >= 0
               else f"உங்கள் {rupees(contact['amount'])} ரூபாய் payment {when} அன்று கட்ட வேண்டியது, இன்னும் வரவில்லை.")
    return PAYMENT_NOTE.format(
        say_due=say_due,
        name=contact["name"] or "the customer", amount=rupees(contact["amount"]),
        due=due.strftime("%A %d %B %Y"), due_when=due_when, details=contact["details"] or "-",
        pay_how=contact["pay_how"] or "ask them to contact the business", history=history)


def _flow_values(agent: dict, contact: dict | None) -> dict:
    """The details a call flow can say, like {name} (see flow.PLACEHOLDERS)."""
    values = {"business": agent["business_name"]}
    if contact:
        values |= {"name": contact["name"] or "", "details": contact["details"] or "",
                   "amount": rupees(contact["amount"]) if contact["amount"] else "",
                   "due_date": contact["due_date"].strftime("%d %B") if contact["due_date"] else ""}
    return values


async def _route_inbound(db: Database, did: str, from_trunk: bool):
    """Which business answers: by the dialled number; for trunk calls with an unknown
    number, by TRUNK_DEFAULT_NUMBER."""
    number = phone.normalize(did)
    route = await db.resolve_number(number) if number else None
    if route is None and from_trunk and config.trunk_default_number:
        number = phone.normalize(config.trunk_default_number)
        route = await db.resolve_number(number)
    return number, route


async def _warm_up(llm: OLLamaLLMService, context: LLMContext) -> None:
    """Have the AI read its instructions while the greeting plays. Ollama keeps what it read
    (prompt cache), so the caller's first answer only adds the new words. Without this, the
    first answer of every call waits for the whole prompt (~1,400 tokens: about 11 s on a
    4-CPU server)."""
    try:
        snapshot = LLMContext(messages=[dict(m) for m in context.get_messages()],
                              tools=context.tools, tool_choice=context.tool_choice)
        await llm.run_inference(snapshot, max_tokens=1)
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001 - only a speed-up; the call works without it
        logger.debug(f"AI warm-up failed: {e}")


async def run_call(websocket: WebSocket, db: Database, http: aiohttp.ClientSession) -> None:
    q = websocket.query_params
    did, caller, asterisk_id = q.get("did", ""), phone.normalize(q.get("caller", "")), q.get("call_id", "")
    transfer_failed = q.get("transfer_failed") == "1"
    contact = None
    if q.get("contact"):
        # Outbound campaign call, started by our own dialer (see dialer.py). The business id
        # comes from Asterisk, and RLS makes sure the contact belongs to that business.
        try:
            business_id, contact_id = UUID(q.get("biz", "")), UUID(q["contact"])
        except ValueError:
            logger.warning(f"Bad outbound call parameters {dict(q)}")
            await websocket.close()
            return
        contact = await db.load_contact(business_id, contact_id)
        if contact is None:
            logger.warning(f"Outbound contact {contact_id} not found")
            await websocket.close()
            return
        agent_id, number, limit = contact["agent_id"], phone.normalize(config.outbound_caller_id), None
        logger.info(f"Outbound call to {caller!r} answered ({asterisk_id})")
    else:
        number, route = await _route_inbound(db, did, q.get("src") == "trunk")
        logger.info(f"Incoming call to {did!r} from {caller!r} ({asterisk_id})"
                    f"{' after a failed transfer' if transfer_failed else ''}")
        if route is None:
            logger.warning(f"No business owns number {did!r}; hanging up")
            await websocket.close()
            return
        business_id, agent_id, limit = route["business_id"], route["agent_id"], route["max_concurrent_calls"]

    # Outbound calls were already checked against the limit by the dialer.
    if limit is not None and _active_calls[business_id] >= limit:
        logger.warning(f"Business {business_id} is at its limit of {limit} calls")
        await websocket.close()
        return

    agent = await db.load_agent(business_id, agent_id)
    if agent is None:
        logger.error(f"Agent {agent_id} not found for business {business_id}")
        await websocket.close()
        return

    call_id = await db.start_call(business_id, agent_id, number, caller, asterisk_id,
                                  "outbound" if contact else "inbound")
    _active_calls[business_id] += 1
    if contact:
        await db.contact_answered(business_id, contact["id"], call_id)
    state: dict = {"outcome": None}
    context = None
    flow_runner = None
    try:
        tz = ZoneInfo(config.timezone)
        now = dt.datetime.now(tz).strftime("%A %d %B %Y, %I:%M %p")
        ivr = agent["ivr"]
        if isinstance(ivr, str):
            ivr = json.loads(ivr)
        has_resources = agent["resource_count"] > 0
        # After a failed transfer, don't offer another one.
        transfer_number = None if transfer_failed else agent["transfer_number"]

        after_speech = AfterSpeech()
        control = CallControl(asterisk_id, after_speech, state)
        tools = build_tools(db, business_id, call_id, caller, control, tz, has_resources,
                            transfer_number, contact_id=contact["id"] if contact else None,
                            payment=bool(contact and contact["kind"] == "payment"))
        context = LLMContext(
            messages=[{"role": "system", "content": SYSTEM_PROMPT.format(
                business=agent["business_name"], instructions=agent["instructions"],
                booking_rules=BOOKING_RULES if has_resources else "",
                transfer_rules=TRANSFER_RULES if transfer_number else "")}],
            tools=tools,
        )
        # The time goes in its own note after the instructions and tools. Ollama reuses the part
        # of a prompt it has already read; with the time on line 2 (it changes every minute) it
        # re-read all ~1,700 tokens on every call: about 16 s on a 4-core CPU.
        context.add_message({"role": "system", "content": f"Now: {now} (India time)."})
        # A call flow drawn in the dashboard replaces the greeting and keypad menu: the
        # business's incoming-calls flow, or the campaign's flow (not for payment reminders).
        raw_flow = None
        if transfer_failed:
            pass
        elif contact:
            raw_flow = contact["flow"] if contact["kind"] != "payment" else None
        elif agent["flow_on"]:
            raw_flow = agent["flow"]
        flow = flowlib.fill_flow(flowlib.load(raw_flow), _flow_values(agent, contact))
        if contact and contact["kind"] == "payment":
            context.add_message({"role": "system", "content": _payment_note(contact, tz)})
        elif contact:
            context.add_message({"role": "system", "content": OUTBOUND_NOTE.format(
                name=contact["name"] or "unknown", details=contact["details"] or "-",
                goal=contact["goal"] or "Follow the instructions you get when the call flow hands "
                                        "the call to you. Help with what they ask.")})
        holiday = await db.closed_note(business_id, dt.datetime.now(tz).date())
        if holiday is not None:
            context.add_message({"role": "system", "content": HOLIDAY_NOTE.format(
                why=f" ({holiday})" if holiday else "")})
        if transfer_failed:
            context.add_message({"role": "system", "content": TRANSFER_FAILED_NOTE})
            greeting = TRANSFER_FAILED_TA
        elif contact:
            greeting = contact["opening"].replace("{name}", contact["name"] or "").strip()
            ivr = None
        elif ivr and ivr.get("menu"):
            greeting = ivr["menu"]
        else:
            greeting = agent["greeting"]
        if flow:
            flow_runner = FlowRunner(flow, control, context, tz, holiday=holiday is not None)
            ivr = None
        user_agg, assistant_agg = LLMContextAggregatorPair(
            context,
            user_params=LLMUserAggregatorParams(
                vad_analyzer=SileroVADAnalyzer(),
                # End the caller's turn after a short silence. Language-independent,
                # unlike the default smart-turn model. Shorter = faster replies but more
                # cut-ins when callers pause mid-sentence.
                user_turn_strategies=UserTurnStrategies(
                    stop=[SpeechTimeoutUserTurnStopStrategy(
                        user_speech_timeout=config.turn_end_silence)]
                ),
            ),
        )

        transport = AsteriskWebsocketTransport(websocket=websocket)
        stt = SharedWhisperSTTService(
            settings=SharedWhisperSTTService.Settings(model=config.whisper_model, language=Language.TA,
                                                      no_speech_prob=NO_SPEECH_MAX),
        )
        llm = OLLamaLLMService(
            base_url=config.ollama_url,
            settings=OLLamaLLMService.Settings(
                model=config.ollama_model, temperature=config.llm_temperature, top_p=config.llm_top_p,
                presence_penalty=config.llm_presence_penalty, max_tokens=config.llm_max_tokens),
        )
        tts = HttpTTSService(url=config.tts_url, session=http, voice=agent["voice"],
                             speaker_id=agent["voice_speaker"])
        # A call flow may never reach the AI (keypad-only flows), so only warm up when the
        # AI talks from the start.
        warm_up = asyncio.create_task(_warm_up(llm, context) if not flow_runner else asyncio.sleep(0))

        keypad = [KeypadMenu(ivr, control, context)] if ivr and not transfer_failed else []
        if flow_runner:
            before_stt, after_stt, after_tts = [flow_runner.keys], [flow_runner.gate], [flow_runner.clock]
        else:
            before_stt, after_stt, after_tts = [*keypad, GreetOnMediaStart(greeting)], [], []
        if has_resources:
            after_stt.append(TimeHint())
        after_stt.append(IntentHint(can_cancel=has_resources))
        pipeline = Pipeline([
            transport.input(),
            *before_stt,
            stt,
            *after_stt,
            user_agg,
            # Clear cancel requests and (on incoming calls) goodbyes are handled in code. Campaign
            # calls leave the goodbye to the AI: it must save the customer's answer first.
            CallerIntents(control, cancel=next((t.handler for t in tools if t.name == "cancel_booking"), None),
                          goodbye=contact is None),
            llm,
            tts,
            *after_tts,
            after_speech,
            transport.output(),
            assistant_agg,
        ])
        worker = PipelineWorker(
            pipeline,
            params=PipelineParams(audio_in_sample_rate=SAMPLE_RATE, audio_out_sample_rate=SAMPLE_RATE),
        )

        @transport.event_handler("on_client_disconnected")
        async def on_client_disconnected(transport, client):
            logger.info(f"Call {call_id} hung up")
            await worker.cancel()

        async def call_time_limit():
            await asyncio.sleep(config.max_call_seconds)
            logger.warning(f"Call {call_id} hit the {config.max_call_seconds}s limit")
            state["outcome"] = state["outcome"] or "time_limit"
            await worker.cancel()

        timer = asyncio.create_task(call_time_limit())
        try:
            runner = WorkerRunner(handle_sigint=False)
            await runner.add_workers(worker)
            await runner.run()
        finally:
            timer.cancel()
            warm_up.cancel()
    finally:
        _active_calls[business_id] -= 1
        if flow_runner:
            flow_runner.stop()
        transcript = _transcript(context) if context else []
        await db.finish_call(business_id, call_id, transcript, state["outcome"] or "completed",
                             flow_runner.answers if flow_runner else None)
        if contact and flow_runner and flow_runner.answers:
            # What they chose in the flow, e.g. "Appointment: Confirm", is the campaign result.
            await db.contact_flow_result(business_id, contact["id"], "; ".join(
                f"{a['label']}: {a['answer']}" for a in flow_runner.answers if a["answer"]))
        if contact:  # if a transfer fails, the call comes back and marks it answered again
            await db.contact_finished(business_id, contact["id"])
        logger.info(f"Call {call_id} saved ({len(transcript)} turns, outcome={state['outcome']})")
