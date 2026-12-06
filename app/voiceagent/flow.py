"""Call flows drawn in the dashboard's flow builder: steps joined by arrows.

A flow is JSON: {"nodes": [...], "links": [...]}. Every node has an id, a type, a position
(x, y) and the fields of its type. A link joins one output ("port") of a node to another node.

    start     -> next                       where an incoming call begins
    say       -> next                       speak a sentence
    ask       -> next                       ask a question, save the spoken answer
    menu      -> one port per key, "none"   keypad menu (callers can also say the number)
    hours     -> open, closed               branch on opening hours
    ai        (end)                         the AI takes the call from here, with a goal
    transfer  (end)                         connect to a staff phone
    hangup    (end)                         say goodbye and hang up

This module only checks and stores flows (used by the dashboard and the call app).
Running a flow during a call is in flowrun.py.
"""
from __future__ import annotations

import json
import re

from . import phone
from .booking import WEEKDAY_KEYS

MAX_BYTES = 64_000
MAX_NODES = 60
MAX_TEXT = 500
KEYS = "1234567890"
_ID = re.compile(r"^[A-Za-z0-9_-]{1,24}$")
_TRANSFER = re.compile(r"^\+?[0-9]{2,15}$")
_HHMM = re.compile(r"^([01]?\d|2[0-3])[:.]([0-5]\d)$")

TYPES = {
    "start": "Call starts",
    "say": "Say",
    "ask": "Ask a question",
    "menu": "Keypad menu",
    "hours": "Open or closed?",
    "ai": "AI assistant",
    "transfer": "Connect to staff",
    "hangup": "End the call",
}
ENDS = {"ai", "transfer", "hangup"}

# What the phone says when a step's own sentence is left empty.
NOT_HEARD_TA = "மன்னிக்கவும், சரியாக கேட்கவில்லை."
GOODBYE_TA = "அழைத்ததற்கு நன்றி. வணக்கம்!"
HOLD_TA = "ஒரு நிமிடம், இணைக்கிறேன்."
HELP_TA = "சொல்லுங்க, எப்படி உதவ முடியும்?"


class FlowError(ValueError):
    pass


def ports(node: dict) -> list[str]:
    t = node.get("type")
    if t in ("start", "say", "ask"):
        return ["next"]
    if t == "menu":
        return [k for k in KEYS if k in (node.get("keys") or {})] + ["none"]
    if t == "hours":
        return ["open", "closed"]
    return []


def _text(node: dict, field: str, label: str, errors: list, *, required: bool, max_len: int = MAX_TEXT) -> str:
    value = node.get(field)
    value = value.strip() if isinstance(value, str) else ""
    if required and not value:
        errors.append(f"{label}: write the text.")
    if len(value) > max_len:
        errors.append(f"{label}: too long (max {max_len} characters).")
        value = value[:max_len]
    return value


def parse_span_list(raw: str) -> list[tuple[str, str]] | None:
    """'09:00-13:00, 14:00-18:00' -> [('09:00','13:00'), ...]; '' = closed. None if unreadable."""
    spans = []
    for part in re.split(r"[,;]", raw or ""):
        part = part.strip()
        if not part:
            continue
        a, sep, b = part.partition("-")
        ma, mb = _HHMM.match(a.strip()), _HHMM.match(b.strip())
        if not (sep and ma and mb):
            return None
        a, b = f"{int(ma.group(1)):02d}:{ma.group(2)}", f"{int(mb.group(1)):02d}:{mb.group(2)}"
        if a >= b:
            return None
        spans.append((a, b))
    return sorted(spans)


def validate(data) -> tuple[dict, list[str], list[str]]:
    """Check a flow from the builder. Returns (clean flow, errors, warnings).
    Only known fields are kept, so nothing else from the browser is ever stored."""
    if isinstance(data, (str, bytes)):
        if len(data) > MAX_BYTES:
            raise FlowError("The flow is too big.")
        try:
            data = json.loads(data)
        except ValueError:
            raise FlowError("The flow could not be read. Reload the page and try again.") from None
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), list) or not isinstance(data.get("links", []), list):
        raise FlowError("The flow could not be read. Reload the page and try again.")
    if len(data["nodes"]) > MAX_NODES:
        raise FlowError(f"Too many steps (max {MAX_NODES}).")

    errors, warnings, nodes, by_id = [], [], [], {}
    for raw in data["nodes"]:
        if not isinstance(raw, dict):
            raise FlowError("The flow could not be read.")
        nid, t = str(raw.get("id", "")), raw.get("type")
        if not _ID.match(nid) or nid in by_id or t not in TYPES:
            raise FlowError("The flow could not be read (bad step).")
        try:
            x, y = float(raw.get("x", 0)), float(raw.get("y", 0))
        except (TypeError, ValueError):
            x, y = 0.0, 0.0
        node = {"id": nid, "type": t, "x": round(min(max(x, 0), 6000)), "y": round(min(max(y, 0), 6000))}
        label = f"'{TYPES[t]}' step"
        if t == "say":
            node["text"] = _text(raw, "text", label, errors, required=True)
        elif t == "ask":
            node["text"] = _text(raw, "text", label, errors, required=True)
            node["label"] = _text(raw, "label", f"{label} (save as)", errors, required=False, max_len=60) or "Answer"
        elif t == "menu":
            node["text"] = _text(raw, "text", label, errors, required=True)
            keys = raw.get("keys") if isinstance(raw.get("keys"), dict) else {}
            node["keys"] = {}
            for k in KEYS:
                v = keys.get(k)
                if isinstance(v, str) and v.strip():
                    node["keys"][k] = v.strip()[:40]
            if not node["keys"]:
                errors.append(f"{label}: add at least one option.")
            node["label"] = _text(raw, "label", f"{label} (save as)", errors, required=False, max_len=60) or "Choice"
        elif t == "hours":
            hours = raw.get("hours") if isinstance(raw.get("hours"), dict) else {}
            node["hours"] = {}
            for d in WEEKDAY_KEYS:
                spans = parse_span_list(str(hours.get(d) or ""))
                if spans is None:
                    errors.append(f"{label}: {d.capitalize()} hours: write them like 09:00-13:00, 14:00-18:00.")
                    spans = []
                node["hours"][d] = ", ".join(f"{a}-{b}" for a, b in spans)
        elif t == "ai":
            node["goal"] = _text(raw, "goal", f"{label} (goal)", errors, required=False, max_len=2000)
            node["text"] = _text(raw, "text", f"{label} (first sentence)", errors, required=False)
        elif t == "transfer":
            number = phone.normalize(str(raw.get("number") or ""))
            if not _TRANSFER.match(number or ""):
                errors.append(f"{label}: write the staff phone number.")
            node["number"] = number
            node["text"] = _text(raw, "text", label, errors, required=False)
        elif t == "hangup":
            node["text"] = _text(raw, "text", label, errors, required=False)
        nodes.append(node)
        by_id[nid] = node

    starts = [n for n in nodes if n["type"] == "start"]
    if len(starts) != 1:
        errors.append("The flow needs exactly one 'Call starts' step.")

    links, used = [], set()
    for raw in data.get("links", [])[:300]:
        if not isinstance(raw, dict):
            continue
        a, port, b = str(raw.get("from", "")), str(raw.get("port", "")), str(raw.get("to", ""))
        if a not in by_id or b not in by_id or a == b or port not in ports(by_id[a]):
            continue                       # stale arrow (e.g. a removed key): drop it
        if by_id[b]["type"] == "start" or (a, port) in used:
            continue
        used.add((a, port))
        links.append({"from": a, "port": port, "to": b})

    # Warnings: things that work, but probably not as meant.
    for n in nodes:
        unknown = sorted({m for f in ("text", "goal") for m in _PLACEHOLDER.findall(n.get(f) or "")
                          if m not in PLACEHOLDERS})
        if unknown:
            names = ", ".join("{" + u + "}" for u in unknown)
            warnings.append(f"'{TYPES[n['type']]}' step uses {names}, which is not a customer detail. "
                            f"You can use {', '.join('{' + p + '}' for p in PLACEHOLDERS)}.")
    nxt = {(link["from"], link["port"]): link["to"] for link in links}
    if len(starts) == 1:
        seen, todo = set(), [starts[0]["id"]]
        while todo:
            nid = todo.pop()
            if nid in seen:
                continue
            seen.add(nid)
            todo += [nxt[(nid, p)] for p in ports(by_id[nid]) if (nid, p) in nxt]
        for n in nodes:
            if n["id"] not in seen:
                warnings.append(f"A '{TYPES[n['type']]}' step is not connected to anything, so calls never reach it.")
        for n in nodes:
            if n["id"] in seen and n["type"] not in ENDS:
                missing = [p for p in ports(n) if (n["id"], p) not in nxt and p != "none"]
                if missing:
                    warnings.append(f"'{TYPES[n['type']]}' has a way out with nothing after it; the AI takes the call there.")
    return {"nodes": nodes, "links": links}, errors, warnings


def load(value) -> dict | None:
    """A stored flow (already checked when saved), or None."""
    if not value:
        return None
    data = json.loads(value) if isinstance(value, str) else value
    try:
        clean, errors, _ = validate(data)
    except FlowError:
        return None
    return None if errors else clean


# ---- customer details in a step's text: "வணக்கம் {name}!" --------------------------------------

PLACEHOLDERS = ("name", "details", "amount", "due_date", "business")
_PLACEHOLDER = re.compile(r"\{([A-Za-z_]+)\}")


def fill(text: str, values: dict) -> str:
    """Put the customer's details into a sentence. A detail we do not have (or an unknown
    {word}) becomes empty, and the gap it leaves is tidied ("வணக்கம் , ..." -> "வணக்கம், ...")."""
    if not text or "{" not in text:
        return text
    out = _PLACEHOLDER.sub(lambda m: str(values.get(m.group(1)) or ""), text)
    out = re.sub(r"[ \t]+([,.!?])", r"\1", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out.strip()


def fill_flow(flow: dict | None, values: dict) -> dict | None:
    """A copy of the flow with the details filled into every sentence and AI goal."""
    if not flow:
        return flow
    nodes = []
    for n in flow["nodes"]:
        n = dict(n)
        for f in ("text", "goal"):
            if isinstance(n.get(f), str):
                n[f] = fill(n[f], values)
        nodes.append(n)
    return {"nodes": nodes, "links": flow["links"]}


# ---- ready-made flows any business can start from --------------------------------------------

def _n(nid, t, x, y, **fields):
    return {"id": nid, "type": t, "x": x, "y": y, **fields}


def _l(a, port, b):
    return {"from": a, "port": port, "to": b}


OPEN_HOURS = {d: "09:00-19:00" for d in WEEKDAY_KEYS[:6]} | {"sun": ""}


def templates(business: str, staff: str | None = None) -> dict[str, dict]:
    staff = staff or ""
    hello = f"வணக்கம்! {business}-க்கு அழைத்ததற்கு நன்றி."
    help_line = "சொல்லுங்க, எப்படி உதவ முடியும்?"
    return {
        "receptionist": {
            "for": "incoming",
            "title": "AI receptionist with open hours",
            "about": "In open hours the AI answers everything. When closed, it says so and takes a message.",
            "flow": {"nodes": [
                _n("start", "start", 40, 160),
                _n("hours", "hours", 320, 140, hours=OPEN_HOURS),
                _n("ai", "ai", 600, 40, goal="Answer questions, take bookings and messages.",
                   text=f"{hello} {help_line}"),
                _n("closed", "say", 600, 260, text="இப்போது எங்கள் அலுவலகம் மூடப்பட்டுள்ளது."),
                _n("msg", "ai", 880, 260, goal="The business is closed now. Take a message: name, phone number and what they need.",
                   text="உங்கள் பெயர் மற்றும் தேவையைச் சொல்லுங்கள், நாங்கள் திரும்ப அழைக்கிறோம்."),
            ], "links": [_l("start", "next", "hours"), _l("hours", "open", "ai"), _l("hours", "closed", "closed"),
                         _l("closed", "next", "msg")]},
        },
        "staff_first": {
            "for": "incoming",
            "title": "Staff first, AI backup",
            "about": "In open hours your staff phone rings first; if nobody picks up, the AI takes a message. "
                     "When closed, the AI answers.",
            # A transfer nobody answers comes back to the AI, which takes a message (bot.py).
            "flow": {"nodes": [
                _n("start", "start", 40, 160),
                _n("hours", "hours", 320, 140, hours=OPEN_HOURS),
                _n("staff", "transfer", 600, 40, number=staff, text=f"{hello} ஒரு நிமிடம், இணைக்கிறேன்."),
                _n("ai", "ai", 600, 260, goal="The business is closed now. Answer questions, take bookings and messages.",
                   text=f"{hello} இப்போது அலுவலகம் மூடப்பட்டுள்ளது. சொல்லுங்க, எப்படி உதவ முடியும்?"),
            ], "links": [_l("start", "next", "hours"), _l("hours", "open", "staff"), _l("hours", "closed", "ai")]},
        },
        "menu": {
            "for": "incoming",
            "title": "Keypad menu: bookings, staff, questions",
            "about": "Callers press 1 to book, 2 to talk to your staff, 3 for anything else.",
            "flow": {"nodes": [
                _n("start", "start", 40, 180),
                _n("hello", "say", 320, 160, text=hello),
                _n("menu", "menu", 600, 140,
                   text="Booking-க்கு 1 அழுத்தவும். எங்கள் staff-இடம் பேச 2 அழுத்தவும். மற்ற கேள்விகளுக்கு 3 அழுத்தவும்.",
                   keys={"1": "Booking", "2": "Talk to staff", "3": "Questions"}),
                _n("book", "ai", 880, 20, goal="The caller wants to book. Find a free time and book it.",
                   text="சரி, எந்த நாள், எந்த நேரம் வேண்டும்?"),
                _n("staff", "transfer", 880, 210, number=staff, text="ஒரு நிமிடம், இணைக்கிறேன்."),
                _n("other", "ai", 880, 390, goal="Answer the caller's questions.", text=help_line),
            ], "links": [_l("start", "next", "hello"), _l("hello", "next", "menu"), _l("menu", "1", "book"),
                         _l("menu", "2", "staff"), _l("menu", "3", "other"), _l("menu", "none", "other")]},
        },
        "payments": {
            "for": "incoming",
            "title": "Payments and accounts helpline",
            "about": "For finance, fees or bills: callers hear how to pay, or reach your accounts team.",
            "flow": {"nodes": [
                _n("start", "start", 40, 180),
                _n("menu", "menu", 320, 140,
                   text=f"{hello} பணம் செலுத்தும் விவரங்களுக்கு 1 அழுத்தவும். "
                        "கணக்கு பற்றி பேச 2 அழுத்தவும். மற்ற கேள்விகளுக்கு 3 அழுத்தவும்.",
                   keys={"1": "How to pay", "2": "Accounts team", "3": "Questions"}),
                _n("how", "say", 600, 20, text="UPI அல்லது எங்கள் அலுவலகத்தில் பணம் செலுத்தலாம்."),
                _n("bye", "hangup", 880, 20, text="அழைத்ததற்கு நன்றி. வணக்கம்!"),
                _n("acct", "transfer", 600, 210, number=staff, text="ஒரு நிமிடம், இணைக்கிறேன்."),
                _n("qs", "ai", 600, 390, goal="Answer questions about payments and accounts. "
                   "Never share account details unless the caller confirms their name and registered number.",
                   text=help_line),
            ], "links": [_l("start", "next", "menu"), _l("menu", "1", "how"), _l("how", "next", "bye"),
                         _l("menu", "2", "acct"), _l("menu", "3", "qs"), _l("menu", "none", "qs")]},
        },
        "details": {
            "for": "incoming",
            "title": "Collect details first",
            "about": "Ask the caller's name and need, then hand over to the AI with that information.",
            "flow": {"nodes": [
                _n("start", "start", 40, 160),
                _n("hello", "say", 320, 140, text=hello),
                _n("name", "ask", 600, 140, text="உங்கள் பெயர் என்ன?", label="Name"),
                _n("need", "ask", 880, 140, text="உங்களுக்கு என்ன உதவி வேண்டும்?", label="Need"),
                _n("ai", "ai", 1160, 140, goal="Help with what they need; you already have their name.",
                   text="சரி, பார்க்கிறேன்."),
            ], "links": [_l("start", "next", "hello"), _l("hello", "next", "name"), _l("name", "next", "need"),
                         _l("need", "next", "ai")]},
        },
        # For campaigns (we call the customer). {name}, {details}... come from the contact list.
        "appointment": {
            "for": "outgoing",
            "title": "Confirm appointments",
            "about": "Customers press 1 to confirm, 2 to change the time (the AI finds a new one), 3 to cancel.",
            "flow": {"nodes": [
                _n("start", "start", 40, 180),
                _n("menu", "menu", 320, 140, label="Appointment",
                   text="வணக்கம் {name}! {business}-லிருந்து அழைக்கிறோம். உங்கள் appointment: {details}. "
                        "உறுதி செய்ய 1 அழுத்தவும். நேரம் மாற்ற 2 அழுத்தவும். ரத்து செய்ய 3 அழுத்தவும்.",
                   keys={"1": "Confirm", "2": "Change time", "3": "Cancel"}),
                _n("ok", "say", 600, 20, text="நன்றி! உங்கள் appointment உறுதி செய்யப்பட்டது."),
                _n("bye1", "hangup", 880, 20),
                _n("move", "ai", 600, 210, goal="The customer wants to change their appointment ({details}). "
                   "Find a new time that suits them and book it.",
                   text="சரி, எந்த நாள், எந்த நேரம் உங்களுக்கு வசதி?"),
                _n("cancel", "say", 600, 390, text="சரி, உங்கள் appointment ரத்து செய்யப்பட்டது."),
                _n("bye2", "hangup", 880, 390),
                _n("ask", "ai", 320, 480, goal="Ask if they can come for their appointment ({details}). "
                   "Confirm it, change the time, or cancel it, as they wish."),
            ], "links": [_l("start", "next", "menu"), _l("menu", "1", "ok"), _l("ok", "next", "bye1"),
                         _l("menu", "2", "move"), _l("menu", "3", "cancel"), _l("cancel", "next", "bye2"),
                         _l("menu", "none", "ask")]},
        },
        "order": {
            "for": "outgoing",
            "title": "Confirm cash-on-delivery orders",
            "about": "Customers press 1 to confirm the order, 2 to cancel it, 3 to ask the AI a question.",
            "flow": {"nodes": [
                _n("start", "start", 40, 180),
                _n("menu", "menu", 320, 140, label="Order",
                   text="வணக்கம் {name}! {business}-லிருந்து அழைக்கிறோம். உங்கள் order: {details}. "
                        "Cash on delivery-க்கு உறுதி செய்ய 1 அழுத்தவும். ரத்து செய்ய 2 அழுத்தவும். "
                        "கேள்விகளுக்கு 3 அழுத்தவும்.",
                   keys={"1": "Confirm", "2": "Cancel", "3": "Questions"}),
                _n("ok", "say", 600, 20, text="நன்றி! உங்கள் order உறுதி செய்யப்பட்டது. விரைவில் வந்து சேரும்."),
                _n("bye1", "hangup", 880, 20),
                _n("cancel", "say", 600, 210, text="சரி, உங்கள் order ரத்து செய்யப்பட்டது."),
                _n("bye2", "hangup", 880, 210),
                _n("qs", "ai", 600, 390, goal="Answer questions about the order ({details}). "
                   "At the end, ask if they confirm the cash-on-delivery order.",
                   text=help_line),
            ], "links": [_l("start", "next", "menu"), _l("menu", "1", "ok"), _l("ok", "next", "bye1"),
                         _l("menu", "2", "cancel"), _l("cancel", "next", "bye2"), _l("menu", "3", "qs"),
                         _l("menu", "none", "qs")]},
        },
        "feedback": {
            "for": "outgoing",
            "title": "Ask for a rating",
            "about": "Customers rate you from 1 to 5. For a low rating, the AI asks what went wrong.",
            "flow": {"nodes": [
                _n("start", "start", 40, 180),
                _n("menu", "menu", 320, 140, label="Rating",
                   text="வணக்கம் {name}! {business}-லிருந்து அழைக்கிறோம். எங்கள் சேவை எப்படி இருந்தது? "
                        "1 முதல் 5 வரை ஒரு எண்ணை அழுத்தவும். மிக நன்று என்றால் 5, மோசம் என்றால் 1.",
                   keys={"1": "1 - Very poor", "2": "2 - Poor", "3": "3 - OK", "4": "4 - Good",
                         "5": "5 - Very good"}),
                _n("thanks", "say", 600, 20, text="மிக்க நன்றி! உங்கள் கருத்து எங்களுக்கு மிகவும் உதவும்."),
                _n("bye1", "hangup", 880, 20),
                _n("why", "ai", 600, 240, goal="The customer gave a low rating. Politely ask what went wrong "
                   "and what we can do better. Put their answer in the summary.",
                   text="மன்னிக்கவும். என்ன குறை இருந்தது என்று சொல்ல முடியுமா?"),
                _n("bye2", "hangup", 600, 440),
            ], "links": [_l("start", "next", "menu"), _l("menu", "5", "thanks"), _l("menu", "4", "thanks"),
                         _l("thanks", "next", "bye1"), _l("menu", "3", "why"), _l("menu", "2", "why"),
                         _l("menu", "1", "why"), _l("menu", "none", "bye2")]},
        },
    }
