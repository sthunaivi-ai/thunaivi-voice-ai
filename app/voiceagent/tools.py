"""Tools the AI can use during a call. Each tool is bound to one call and one business,
so the business id never comes from the AI (a caller cannot trick it into another tenant)."""
from __future__ import annotations

import datetime as dt
import re
from uuid import UUID
from zoneinfo import ZoneInfo

from loguru import logger
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.frames.frames import FunctionCallResultProperties, TTSSpeakFrame
from pipecat.services.llm_service import FunctionCallParams

from . import booking, notify
from .callcontrol import CallControl
from .db import Database

GOODBYE_TA = "அழைத்ததற்கு நன்றி. வணக்கம்!"
# Payment reminder answers, with the English summary shown to the business.
PAYMENT_ANSWERS = {"paid": "Says already paid", "promised": "Promised to pay", "cannot_pay": "Cannot pay now",
                   "dispute": "Disputes the amount", "not_available": "Person not available"}
TRANSFER_HOLD_TA = "ஒரு நிமிடம், உங்களை எங்கள் staff-இடம் இணைக்கிறேன்."
ASK_DAY_TA = "எந்த நாள் வேணும்னு சொல்லுங்க?"
ASK_TIME_TA = "எந்த நேரம் வேணும்னு சொல்லுங்க?"
ASK_NAME_TA = "உங்கள் பெயர் சொல்லுங்க."


def _either(items: list[str]) -> str:
    """'a', 'a அல்லது b', 'a, b அல்லது c'."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " அல்லது " + items[-1]


async def reply(params: FunctionCallParams, result: dict, say: str):
    """Return a booking result and speak a ready-made Tamil sentence for it, without a second
    AI round. On a CPU that round takes 4-8 s, and the small model's own Tamil for dates and
    times was often wrong ("11 is free" when it was full). The sentence goes into the AI's
    conversation like anything else it says."""
    llm = getattr(params, "llm", None)
    if llm is None:                      # tests call the tools without a running AI
        await params.result_callback(result)
        return
    await params.result_callback(result, properties=FunctionCallResultProperties(run_llm=False))
    await llm.push_frame(TTSSpeakFrame(say))
# A booking is only made after the caller's last words say yes (small models sometimes
# book before asking). "book பண்ணுங்க" also counts: the caller asked for it directly.
# A yes word must open the reply ("ஆமாம் சரி"): "காலை 11 மணி சரியா இருக்கும்" ("11 is fine")
# answers the time question, not the read-back. "Do it" words count anywhere.
_YES_START = ("ஆமாம்", "ஆமா", "ஆம்", "சரி", "ஓகே", "ஓக்கே", "கரெக்ட்", "உறுதி", "கன்ஃபார்ம்",
              "yes", "yeah", "yep", "ok", "okay", "correct", "confirm", "sure", "s")
_DO_IT = ("போடுங்க", "பண்ணுங்க", "செய்யுங்க", "பண்ணிடுங்க", "போட்டுடுங்க", "book it", "confirm it")
_NO = re.compile(r"^\W*(இல்ல|வேண்டாம்|வேணாம்|no\b|not\b)|சரி இல்ல|தப்பு|wrong")


# Words speech-to-text writes for "cancel" (கேண்சல், கென்சல்...) and "that's all / thanks / bye"
# (அவ்வளவுதான் came out as அவலவுதான், அம்மலவுதான்; நன்றி as நண்டி, நந்தி). The small AI often
# missed these, so the caller's words get a short English hint (see services.IntentHint).
_CANCEL = re.compile(r"க[ேெ](?:ன்|ண்)[சச]|ரத்து|cancel", re.I)
_BYE = re.compile(r"அ(?:வ்|ம்|வ)?(?:வ|ல|ள|ம)?(?:ல|ள)வு\s*(?:த்)?தான|அம்[பவ]லவு|நன்றி|நண்டி|நந்தி|நாந்தி|\bbye\b|போதும்|வச்சிட|வைக்கிறேன்", re.I)
_NOT_BYE = re.compile(r"[?]|என்ன|எப்ப|எவ்வளவு|இவ்வளவு|எங்க|எந்த|வேணும்|வேண்டும்|கேள்வி|இன்னொ|இன்னும்|ஆனா|book|புக்")


_DONT_CANCEL = re.compile(r"(?:க[ேெ](?:ன்|ண்)[சச]\S*|ரத்து\S*|cancel\S*)\s*(?:பண்ண|செய்ய)?\s*(?:வேண்டாம்|வேணாம்)", re.I)


def intent_hint(text: str, can_cancel: bool) -> str | None:
    """'cancel request' or 'saying goodbye' when the caller's words clearly mean that, else None."""
    text = re.sub(r"\([^)]*\)", " ", text)       # leave out our own hints, e.g. "(saying goodbye)"
    if can_cancel and _CANCEL.search(text) and not _DONT_CANCEL.search(text):
        return "cancel request"
    if _BYE.search(text) and not _NOT_BYE.search(text) and len(text.split()) <= 6:
        return "saying goodbye"
    return None


def user_turns(context) -> list[str] | None:
    """Everything the caller said, in order, from the AI's conversation; None if there is none."""
    if context is None:
        return None
    try:
        messages = context.get_messages()
    except Exception:
        return None
    return user_turns_from([m for m in messages if isinstance(m, dict) and m.get("role") == "user"])


def last_user_words(context) -> str | None:
    turns = user_turns(context)
    return None if turns is None else (turns[-1] if turns else "")


def yes_to(read_back: str, context) -> bool:
    """True if the caller's last words say yes AND what they answered was this exact read-back.
    (Once, after "11 is full: 10 or 12?", the caller said "ஆமாம்" and the AI picked 10 itself.)"""
    try:
        messages = [m for m in context.get_messages() if isinstance(m, dict)]
    except Exception:
        return False
    last_user = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=None)
    if last_user is None or not said_yes(user_turns_from([messages[last_user]])[0]):
        return False
    for m in reversed(messages[:last_user]):
        if m.get("role") == "assistant" and isinstance(m.get("content"), str) and m["content"].strip():
            return _plain(m["content"]) == _plain(read_back)
    return False


def _plain(text: str) -> str:
    return re.sub(r"[\s.,?!]+", "", text)


def user_turns_from(messages: list[dict]) -> list[str]:
    out = []
    for m in messages:
        content = m.get("content")
        if isinstance(content, list):
            content = " ".join(p.get("text", "") for p in content if isinstance(p, dict))
        out.append(str(content or ""))
    return out


def said_yes(words: str) -> bool:
    s = (words or "").strip().lower()
    if not s or _NO.search(s):
        return False
    if any(w in s for w in _DO_IT):
        return True
    first = re.findall(r"[\w஀-௿]+", s)[:2]
    # "சரியா" / "சரியாக" (= "right?" / "properly") is not a yes.
    return any(w in _YES_START or (w.startswith("சரி") and not w.startswith("சரியா")) for w in first)


_NOT_NAMES = {"பெயர்", "பேர்", "என்", "என்னுடைய", "வேறு", "சார்", "மேடம்", "அண்ணா", "அக்கா", "திரு", "திருமதி"}


def name_was_said(name: str, all_user_words: str) -> bool:
    """True if the caller said this name (the AI once made up "வேறு பெயர்" = "other name").
    Names in English letters can't be checked against Tamil transcripts, so they pass."""
    if name.isascii():
        return True
    for word in re.findall(r"[஀-௿]+", name):
        if word in _NOT_NAMES:
            continue
        stem = word.rstrip("்")        # "குமார்" -> "குமார", which also matches "குமாருக்கு"
        if len(stem) >= 2 and stem in all_user_words:
            return True
    return False


def build_tools(db: Database, business_id: UUID, call_id: UUID, caller: str,
                control: CallControl, tz: ZoneInfo, has_resources: bool,
                transfer_number: str | None, contact_id: UUID | None = None,
                payment: bool = False) -> list[FunctionSchema]:
    state = control.state

    def now() -> dt.datetime:
        return dt.datetime.now(tz)

    def phone_of(args: dict, params: FunctionCallParams) -> str:
        """The calling number, unless the caller said another full number in this call. The AI
        once filled in a number nobody said, and once cancelled another customer's booking with it."""
        phone = str(args.get("phone", "")).strip()
        turns = user_turns(getattr(params, "context", None))
        if turns is None:          # no conversation to check (tests)
            return phone or caller
        digits = booking.normalize_phone(phone)
        said = re.sub(r"\D", "", " ".join(turns))
        return phone if len(digits) >= 10 and digits in said else caller

    async def take_message(params: FunctionCallParams):
        args = params.arguments or {}
        message = {
            "name": str(args.get("name", "")).strip(),
            "phone": phone_of(args, params),
            "message": str(args.get("message", "")).strip(),
        }
        await db.save_message(business_id, call_id, message)
        state["outcome"] = "message_taken"
        logger.info(f"call {call_id}: message saved {message}")
        notify.fire(db, business_id, "message", "New message from a caller",
                    {"Name": message["name"], "Phone": message["phone"], "Message": message["message"]},
                    f"/calls/{call_id}")
        await params.result_callback({"saved": True})

    async def end_call(params: FunctionCallParams):
        await params.result_callback(
            {"ending": True}, properties=FunctionCallResultProperties(run_llm=False))
        if control.ending:
            return
        control.hang_up_after_speech()
        await params.llm.push_frame(TTSSpeakFrame(GOODBYE_TA))

    async def transfer_to_human(params: FunctionCallParams):
        if control.ending:
            await params.result_callback({"transferring": True},
                                         properties=FunctionCallResultProperties(run_llm=False))
            return
        if not control.transfer_after_speech(transfer_number or ""):
            await params.result_callback(
                {"transferring": False, "reason": "no staff available; take a message instead"})
            return
        await params.result_callback(
            {"transferring": True}, properties=FunctionCallResultProperties(run_llm=False))
        await params.llm.push_frame(TTSSpeakFrame(TRANSFER_HOLD_TA))

    async def check_availability(params: FunctionCallParams):
        args = params.arguments or {}
        logger.info(f"call {call_id}: check_availability {args}")
        day = booking.parse_date(str(args.get("date", "")), now().date())
        if day is None:
            await reply(params, {"error": "could not understand the date"}, ASK_DAY_TA)
            return
        async with db.tenant(business_id) as conn:
            resources = await booking.list_resources(conn)
            res = booking.pick_resource(resources, args.get("what"))
            if res is None:
                await params.result_callback(
                    {"error": "ask what they want to book", "options": [r["name"] for r in resources]})
                return
            free = await booking.free_slots(conn, res, day, tz, now())
            holiday = await booking.closed_note(conn, day)
        # The caller hears dates and times in spoken Tamil, and only a few times (reading out
        # every free slot makes a long, slow answer). The AI gets the same in short digits:
        # Tamil costs this model several tokens per letter, so Tamil here made each turn seconds slower.
        date = booking.say_date(day, now().date())
        asked = booking.parse_time(str(args.get("time", ""))) if args.get("time") else None
        turns = user_turns(getattr(params, "context", None))
        if turns is not None:
            # Use only a time the caller really said: the AI once made up "4:30 PM" when the
            # caller had said no time, and the caller heard "4:30 is not free".
            said = [t for t in map(booking.caller_time, turns) if t]
            if asked not in said:
                asked = booking.caller_time(turns[-1]) if turns else None
        wanted = dt.datetime.combine(day, asked, tz) if asked else None
        offer = booking.nearest(free, wanted)
        times = [booking.say_time(s.time()) for s in offer]
        result = {"date": day.isoformat(), "free": [s.strftime("%H:%M") for s in offer]}
        if holiday is not None:
            say = f"மன்னிக்கவும், {date} அன்று விடுமுறை. வேறு நாள் சொல்லுங்க."
        elif not free:
            say = f"மன்னிக்கவும், {date} அன்று free நேரம் இல்லை. வேறு நாள் சொல்லுங்க."
        elif wanted is None:
            say = f"{date}, {_either(times)} free இருக்கு. எந்த நேரம் வேணும்?"
        elif wanted in free:
            result["asked_time_free"] = True
            say = f"{date}, {booking.say_time(asked)} free இருக்கு. உங்கள் பெயர் சொல்லுங்க."
        else:
            result["asked_time_free"] = False
            say = f"மன்னிக்கவும், {date} {booking.say_time(asked)} free இல்லை. {_either(times)} free இருக்கு. எது வசதி?"
        await reply(params, result, say)

    async def book_appointment(params: FunctionCallParams):
        args = params.arguments or {}
        today = now().date()
        day = booking.parse_date(str(args.get("date", "")), today)
        time = booking.parse_time(str(args.get("time", "")))
        name = str(args.get("name", "")).strip()
        phone = phone_of(args, params)
        logger.info(f"call {call_id}: book_appointment {args}")
        if day is None:
            await reply(params, {"booked": False, "reason": "no clear date"}, ASK_DAY_TA)
            return
        if time is None:
            await reply(params, {"booked": False, "reason": "no clear time"}, ASK_TIME_TA)
            return
        turns = user_turns(getattr(params, "context", None))
        # The AI once put the time in the name, and once made up "வேறு பெயர்" ("other name").
        if (not name or re.search(r"\d|மணி|நாளை|இன்று|காலை|மாலை", name)
                or (turns is not None and not name_was_said(name, " ".join(turns)))):
            await reply(params, {"booked": False, "reason": "no name from the caller yet"}, ASK_NAME_TA)
            return
        start =dt.datetime.combine(day, time, tz)
        date, when = booking.say_date(day, today), booking.say_time(time)
        read_back =f"{date}, {when}, {name} பெயரில் book பண்ணட்டுமா?"
        context = getattr(params, "context", None)
        confirmed = context is None or yes_to(read_back, context)
        async with db.tenant(business_id) as conn:
            resources = await booking.list_resources(conn)
            res = booking.pick_resource(resources, args.get("what"))
            if res is None:
                await params.result_callback(
                    {"booked": False, "reason": "ask what they want to book",
                     "options": [r["name"] for r in resources]})
                return
            if confirmed:
                result = await booking.book(conn, business_id, res, start, name, phone,
                                            str(args.get("notes", "")), call_id, tz, now())
            elif start in (free := await booking.free_slots(conn, res, day, tz, now())):
                result = {"booked": False, "reason": "NOT booked yet: waiting for the caller's yes"}
            else:
                result = {"booked": False, "reason": "slot not available",
                          "free_times_that_day": [s.strftime("%H:%M") for s in free]}
        logger.info(f"call {call_id}: booking {result}")
        if result.get("booked"):
            result = {"booked": True, "date": day.isoformat(), "time": time.strftime("%H:%M")}
            state["outcome"] = "booked"
            notify.fire(db, business_id, "booking", "New booking",
                        {"Name": name, "Phone": phone, "What": res["name"],
                         "When": dt.datetime.combine(day, time).strftime("%a %d %b %Y, %I:%M %p"),
                         "Notes": str(args.get("notes", ""))}, "/bookings")
            say = f"சரி {name}, உங்கள் booking உறுதி ஆகிவிட்டது: {date}, {when}. வேறு ஏதாவது வேணுமா?"
        elif "free_times_that_day" in result:   # offer a few nearby times
            free = [dt.datetime.combine(day, dt.time.fromisoformat(t), tz) for t in result.pop("free_times_that_day")]
            offer = booking.nearest(free, start)
            times = [booking.say_time(s.time()) for s in offer]
            result["free"] = [s.strftime("%H:%M") for s in offer]
            say = (f"மன்னிக்கவும், {date} {when} free இல்லை. {_either(times)} free இருக்கு. எது வசதி?" if times
                   else f"மன்னிக்கவும், {date} அன்று free நேரம் இல்லை. வேறு நாள் சொல்லுங்க.")
        else:                                    # read it back and ask for the yes
            say = read_back
        await reply(params, result, say)

    async def cancel_booking(params: FunctionCallParams):
        args = params.arguments or {}
        phone = phone_of(args, params)
        logger.info(f"call {call_id}: cancel_booking {args} -> phone {phone}")
        day = booking.parse_date(str(args.get("date", "")), now().date()) if args.get("date") else None
        async with db.tenant(business_id) as conn:
            result = await booking.cancel(conn, phone, day, tz, now())
        if result.get("cancelled"):
            state["outcome"] = "cancelled_booking"
            when = dt.datetime.strptime(f"{result['date']} {result['time']}", "%A %d %B %Y %I:%M %p")
            await reply(params, {"cancelled": True, "date": when.date().isoformat(), "time": when.strftime("%H:%M")},
                        f"சரி, உங்கள் {booking.say_date(when.date(), now().date())}, {booking.say_time(when.time())} "
                        "booking cancel ஆகிவிட்டது. வேறு ஏதாவது வேணுமா?")
            return
        await reply(params, result, "மன்னிக்கவும், இந்த நம்பரில் வரவிருக்கும் booking எதுவும் இல்லை. "
                                    "வேறு ஏதாவது வேணுமா?")

    async def save_call_result(params: FunctionCallParams):
        args = params.arguments or {}
        result = str(args.get("result", "")).strip()[:500]
        do_not_call = str(args.get("do_not_call", "")).lower() in ("true", "1", "yes")
        await db.contact_result(business_id, contact_id, result, do_not_call)
        state["outcome"] = "do_not_call" if do_not_call else (state.get("outcome") or "result_saved")
        logger.info(f"call {call_id}: campaign result {result!r} do_not_call={do_not_call}")
        await params.result_callback({"saved": True})

    async def save_payment_answer(params: FunctionCallParams):
        args = params.arguments or {}
        answer = str(args.get("answer", "")).strip().lower()
        if answer not in PAYMENT_ANSWERS:
            await params.result_callback({"saved": False, "reason": f"answer must be one of {list(PAYMENT_ANSWERS)}"})
            return
        note = str(args.get("note", "")).strip()[:400]
        promise = None
        if answer == "promised":
            promise = booking.parse_date(str(args.get("promise_date", "")), now().date())
            if promise is None or not now().date() <= promise <= now().date() + dt.timedelta(days=90):
                await params.result_callback(
                    {"saved": False, "reason": "ask by which date they will pay (within 90 days), then save again"})
                return
        do_not_call = str(args.get("do_not_call", "")).lower() in ("true", "1", "yes")
        summary = PAYMENT_ANSWERS[answer] + (f" by {promise.strftime('%d %b %Y')}" if promise else "")
        if note:
            summary += f": {note}"
        await db.contact_payment_answer(business_id, contact_id, answer, promise, summary, do_not_call)
        state["outcome"] = "do_not_call" if do_not_call else f"pay_{answer}"
        logger.info(f"call {call_id}: payment answer {answer} promise={promise} do_not_call={do_not_call}")
        await params.result_callback({"saved": True})

    tools = [
        FunctionSchema(
            name="take_message",
            description=("Save a message for the business owner: caller's name, phone number and "
                         "what they want. Ask for any missing detail first, then call this once."),
            properties={
                "name": {"type": "string", "description": "Caller's name"},
                "phone": {"type": "string", "description": "Caller's phone number, digits only"},
                "message": {"type": "string", "description": "What the caller wants, in English"},
            },
            required=["name", "message"],
            handler=take_message,
        ),
        FunctionSchema(
            name="end_call",
            description="Hang up after the caller says goodbye or has nothing more to ask.",
            properties={},
            required=[],
            handler=end_call,
        ),
    ]
    if contact_id and payment:
        tools.append(FunctionSchema(
            name="save_payment_answer",
            description="Save what the customer said about the payment. Call it once before ending the call.",
            properties={
                "answer": {"type": "string", "enum": list(PAYMENT_ANSWERS),
                           "description": ("paid = says already paid; promised = will pay by a date; "
                                           "cannot_pay = cannot pay now; dispute = disagrees with the amount "
                                           "or the bill; not_available = the right person was not on the phone "
                                           "or asked to be called later")},
                "promise_date": {"type": "string",
                                 "description": "For promised: the date they will pay, YYYY-MM-DD or a word like friday"},
                "note": {"type": "string", "description": "Short English note, e.g. 'paid by UPI on Monday'"},
                "do_not_call": {"type": "boolean", "description": "true if they asked not to be called again"},
            },
            required=["answer"],
            handler=save_payment_answer,
        ))
    elif contact_id:
        tools.append(FunctionSchema(
            name="save_call_result",
            description="Save the customer's answer for this outbound call, in short English.",
            properties={
                "result": {"type": "string",
                           "description": "e.g. 'confirmed for Monday', 'call back after 6 PM', 'not interested'"},
                "do_not_call": {"type": "boolean",
                                "description": "true if the customer asked not to be called again"},
            },
            required=["result"],
            handler=save_call_result,
        ))
    if transfer_number:
        tools.append(FunctionSchema(
            name="transfer_to_human",
            description=("Connect the caller to a staff member. Use when the caller asks for a "
                         "person/owner, has a complaint, or you cannot help."),
            properties={"reason": {"type": "string", "description": "Why, in a few English words"}},
            required=[],
            handler=transfer_to_human,
        ))
    if has_resources:
        date_desc = "Date as YYYY-MM-DD, or a word like today, tomorrow, monday"
        time_desc = "Time as HH:MM 24-hour, e.g. 16:30"
        tools += [
            FunctionSchema(
                name="check_availability",
                description="Find free booking times on a date. Call before offering times.",
                properties={
                    "date": {"type": "string", "description": date_desc},
                    "time": {"type": "string", "description": time_desc + ", if the caller said a time"},
                    "what": {"type": "string", "description": "What to book, if the business has several"},
                },
                required=["date"],
                handler=check_availability,
            ),
            FunctionSchema(
                name="book_appointment",
                description=("Book a time. First read the date, time and name back to the caller "
                             "and get a yes, then call this. It refuses until the caller has said yes."),
                properties={
                    "date": {"type": "string", "description": date_desc},
                    "time": {"type": "string", "description": time_desc},
                    "name": {"type": "string", "description": "Caller's name"},
                    "phone": {"type": "string", "description": "Caller's phone number, digits only"},
                    "what": {"type": "string", "description": "What to book, if several"},
                    "notes": {"type": "string", "description": "Extra details, e.g. AC not cooling, 4 people"},
                },
                required=["date", "time", "name"],
                handler=book_appointment,
            ),
            FunctionSchema(
                name="cancel_booking",
                description="Cancel the caller's upcoming booking.",
                properties={
                    "phone": {"type": "string", "description": "Phone number used for the booking"},
                    "date": {"type": "string", "description": "Booking date, if the caller says it"},
                },
                required=[],
                handler=cancel_booking,
            ),
        ]
    return tools
