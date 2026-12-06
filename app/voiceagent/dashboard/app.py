"""Web dashboard. Plain HTML pages (no JavaScript), served on 127.0.0.1:8080; put Caddy in
front for HTTPS (see Caddyfile).

Every business page runs its queries inside db.tenant(<the session's business>), so Row-Level
Security decides what is visible. Ids in URLs are only looked up within that business.
"""
from __future__ import annotations

import asyncio
import csv
import datetime as dt
import hmac
import io
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import asyncpg
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

import aiohttp

from .. import auth, manualcall, notify, phone
from .. import booking as bookinglib
from .. import flow as flowlib
from ..booking import WEEKDAY_KEYS
from ..campaigns import (DEFAULT_PAY_DAYS, PAY_DAY_CHOICES, PAYMENT_GOAL, PAYMENT_OPENING,
                         create_campaign, main_agent, parse_contacts, rupees)
from ..config import config
from ..db import Database
from . import browsercall, charts, forms
from .forms import FormError

HERE = Path(__file__).parent
COOKIE = "va_session"
PAGE_SIZE = 50
MAX_UPLOAD = 2 * 1024 * 1024
TZ = ZoneInfo(config.timezone)

db = Database(config.database_url)
limiter = auth.LoginLimiter()

OUTCOMES = {
    None: "In progress", "completed": "Answered", "message_taken": "Message taken",
    "booked": "Booked", "cancelled_booking": "Booking cancelled", "transferred": "Transferred",
    "time_limit": "Time limit", "result_saved": "Answer saved", "do_not_call": "Do not call",
    "pay_paid": "Says paid", "pay_promised": "Promised to pay", "pay_cannot_pay": "Cannot pay",
    "pay_dispute": "Disputes amount", "pay_not_available": "Not available",
    # calls made with the Call button (manualcall.py)
    "manual_talked": "Talked", "manual_no_answer": "No answer", "manual_busy": "Busy",
    "manual_failed": "Could not connect", "manual_missed": "You did not pick up",
    # the end of the call was never reported (app restart, phone system crash): closed by housekeeping
    "ended_unknown": "Ended (no result)", "manual_unknown": "Ended (no result)",
}
NO_LENGTH = {"ended_unknown", "manual_unknown"}     # we do not know when these really ended
DIRECTIONS = {"inbound": ("in", "Incoming"), "outbound": ("out", "Outgoing (AI)"), "manual": ("out", "Your call")}
ERRORS = {
    "nostaff": "Add your phone first (Account, or the staff number in AI receptionist): it rings before the customer's.",
    "number": "That is not a number we can call. Use a 10-digit Indian number, like 98765 43210.",
    "phone": "Could not start the call: the phone system did not answer. Try again in a minute.",
    "dnc": "This number is on your do-not-call list. Remove it there first if they asked you to call.",
    "noremind": "Nobody with a phone number is booked for tomorrow.",
    "noalerts": "Add an alert email or webhook below and press Save changes first.",
}
PAY_STATUS = {
    None: "Not reached yet", "paid": "Paid", "promised": "Promised", "cannot_pay": "Cannot pay",
    "dispute": "Disputes amount", "not_available": "Not available",
}
CONTACT_STATUS = {
    "pending": "Waiting", "calling": "Ringing", "answered": "On the call", "done": "Done",
    "no_answer": "No answer", "failed": "Could not call", "do_not_call": "Do not call",
}
NOTICES = {
    "saved": "Saved.", "cancelled": "Booking cancelled.", "password": "Password changed.",
    "started": "Campaign started. Calls begin within a few seconds (inside calling hours).",
    "paused": "Campaign paused.", "calling": "Calling now. Your phone should ring within a few seconds.",
    "number": "Number added.", "limit": "Call limit changed.",
    "paid": "Marked as paid. The AI will not call this person again.",
    "again": "The AI will call this person again (inside calling hours).",
    "deleted": "Call flow deleted.",
    "ringing": "Your phone is ringing. Pick up, and then we ring the customer. This page updates by itself.",
    "phone_saved": "Your phone is saved. The Call button rings it.",
    "dnc_added": "Added to the do-not-call list. No campaign will call this number.",
    "dnc_removed": "Removed from the do-not-call list.",
    "holiday": "Closed day saved.", "holiday_removed": "Closed day removed.",
    "booked": "Booking added.", "moved": "Booking moved.",
    "remind": "Reminder campaign made from tomorrow's bookings. Check it, then press Start.",
    "done": "Marked as done.", "undone": "Moved back to “To call back”.", "note": "Note saved.",
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.connect()
    yield
    await db.close()


app = FastAPI(title="thunaivi dashboard", lifespan=lifespan, docs_url=None, redoc_url=None,
              openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


def _local(value) -> str:
    return value.astimezone(TZ).strftime("%d %b %Y, %I:%M %p") if value else ""


def _duration(start, end) -> str:
    if not (start and end):
        return ""
    secs = int((end - start).total_seconds())
    return f"{secs // 60}m {secs % 60:02d}s"


_PERSON_ICON = Markup(
    '<svg class="ico" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="8.5" r="3.8"/>'
    '<path d="M4.5 20a7.5 7.5 0 0 1 15 0"/></svg>')


def _initials(value) -> str:
    """Two letters for an avatar from a name; a person icon when there is only a phone number."""
    text = str(value or "").strip()
    if not text or text.lstrip("+").isdigit():
        return _PERSON_ICON
    words = [w for w in text.replace("@", " ").replace(".", " ").split() if w]
    return "".join(w[0] for w in words[:2]).upper()


def _tone(value) -> int:
    """Stable avatar tint (1-6) for a name or number."""
    return sum(map(ord, str(value or ""))) % 6 + 1


def _time(value) -> str:
    return value.astimezone(TZ).strftime("%I:%M %p").lstrip("0") if value else ""


def _day(value) -> str:
    if not value:
        return ""
    local = value.astimezone(TZ).date()
    today = dt.datetime.now(TZ).date()
    if local == today:
        return "Today"
    if local == today - dt.timedelta(days=1):
        return "Yesterday"
    if local == today + dt.timedelta(days=1):
        return "Tomorrow"
    return local.strftime("%d %b")


def _call_length(call) -> str:
    return "" if call["outcome"] in NO_LENGTH else _duration(call["started_at"], call["ended_at"])


templates.env.filters.update(local=_local, initials=_initials, tone=_tone, time=_time, day=_day,
                             rupees=lambda v: rupees(v) if v is not None else "")
templates.env.globals.update(duration=_duration, call_length=_call_length, OUTCOMES=OUTCOMES, CONTACT_STATUS=CONTACT_STATUS,
                             DIRECTIONS=DIRECTIONS, can_call=lambda n: manualcall.customer_target(n or "") is not None,
                             PAY_STATUS=PAY_STATUS, PAY_DAY_CHOICES=PAY_DAY_CHOICES,
                             WEEKDAYS=forms.WEEKDAY_NAMES, format_hours=forms.format_hours,
                             segmented=charts.segmented, CONTACT_COLORS=charts.CONTACT_COLORS,
                             CONTACT_ORDER=charts.CONTACT_ORDER)


# Pages allowed to load our own scripts: the flow builder (/static/flow.js), the Calls
# page keypad (/static/dialpad.js) and the browser test call (/static/trycall.js).
_SCRIPT_PAGES = re.compile(r"^/(flows/[0-9a-fA-F-]{36}|calls|try)$")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    # Pages run no scripts, except the few in _SCRIPT_PAGES, which load only our own files.
    scripts = "'self'" if _SCRIPT_PAGES.match(request.url.path) else "'none'"
    response.headers["Content-Security-Policy"] = (
        f"default-src 'self'; script-src {scripts}; style-src 'self'; img-src 'self'; "
        "form-action 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
    if not request.url.path.startswith("/static"):
        response.headers["Cache-Control"] = "no-store"
    return response


# ---- sessions --------------------------------------------------------------------------

class _Redirect(Exception):
    def __init__(self, to: str):
        self.to = to


@app.exception_handler(_Redirect)
async def _redirect(request: Request, exc: _Redirect):
    return RedirectResponse(exc.to, status_code=303)


async def session(request: Request) -> auth.Session:
    s = await auth.get_session(db, request.cookies.get(COOKIE))
    if s is None:
        raise _Redirect("/login")
    return s


async def business_session(request: Request) -> auth.Session:
    s = await session(request)
    if s.business_id is None:
        raise _Redirect("/admin")
    return s


async def admin_session(request: Request) -> auth.Session:
    s = await session(request)
    if not s.is_admin:
        raise HTTPException(403)
    return s


async def posted(request: Request, s: auth.Session):
    """The submitted form, after checking it came from our own page (CSRF token)."""
    form = await request.form(max_part_size=MAX_UPLOAD)
    if not hmac.compare_digest(str(form.get("csrf", "")), s.csrf):
        raise HTTPException(403, "Form expired. Go back, reload the page and try again.")
    return form


def page(request: Request, template: str, s: auth.Session | None, **ctx):
    notice = ctx.pop("notice", None) or NOTICES.get(request.query_params.get("ok", ""))
    ctx.setdefault("business_name", None)
    if not ctx.get("error"):
        ctx["error"] = ERRORS.get(request.query_params.get("err", ""))
    return templates.TemplateResponse(request, template, {"s": s, "notice": notice, **ctx})


def go(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def safe_back(value, prefix: str = "/") -> str | None:
    """A "go back to" address from a form, only if it is a page of this dashboard
    (browsers treat "/\\evil.com" like "//evil.com")."""
    back = str(value or "")
    if back.startswith(prefix) and back[1:2] not in ("/", "\\") and not any(c in back for c in "\\\r\n\t"):
        return back
    return None


async def business_name(s: auth.Session) -> str:
    async with db.tenant(s.business_id) as conn:
        return await conn.fetchval("SELECT name FROM businesses") or ""


def _json(value):
    return json.loads(value) if isinstance(value, str) else value


_PLAIN_NUMBER = re.compile(r"^\+?[0-9][0-9 ]*$")


def _cell(value) -> str:
    """A spreadsheet cell that Excel will not run as a formula (text starting with = + - @)."""
    if value is None:
        return ""
    if isinstance(value, dt.datetime):
        return value.astimezone(TZ).strftime("%Y-%m-%d %H:%M")
    text = " ".join(str(value).split())
    if text[:1] in ("=", "+", "-", "@") and not _PLAIN_NUMBER.match(text):
        return "'" + text
    return text


def csv_file(filename: str, header: list[str], rows) -> Response:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows([_cell(v) for v in row] for row in rows)
    # The BOM makes Excel read Tamil names correctly.
    return Response("﻿" + out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# ---- login -------------------------------------------------------------------------------

@app.get("/login")
async def login_page(request: Request):
    return page(request, "login.html", None)


@app.post("/login")
async def login(request: Request):
    form = await request.form()
    email, password = str(form.get("email", "")).strip(), str(form.get("password", ""))
    ip = request.client.host if request.client else "?"
    if limiter.blocked(ip, email):
        return page(request, "login.html", None, error="Too many tries. Wait 15 minutes.", email=email)
    token = await auth.login(db, email, password)
    if token is None:
        limiter.failed(ip, email)
        return page(request, "login.html", None, error="Wrong email or password.", email=email)
    response = go("/")
    response.set_cookie(COOKIE, token, max_age=auth.SESSION_HOURS * 3600, httponly=True,
                        samesite="lax", secure=request.url.scheme == "https")
    return response


@app.post("/logout")
async def logout(request: Request):
    s = await session(request)
    await posted(request, s)
    await auth.logout(db, s.token)
    response = go("/login")
    response.delete_cookie(COOKIE)
    return response


@app.get("/account")
async def account(request: Request):
    s = await session(request)
    return page(request, "account.html", s,
                business_name=await business_name(s) if s.business_id else None)


@app.post("/account")
async def change_password(request: Request):
    s = await session(request)
    form = await posted(request, s)
    error = None
    new = str(form.get("new", ""))
    if not await auth.check_password(db, s.email, str(form.get("current", ""))):
        error = "Current password is wrong."
    elif len(new) < auth.MIN_PASSWORD:
        error = f"New password needs at least {auth.MIN_PASSWORD} characters."
    elif new != str(form.get("repeat", "")):
        error = "The two new passwords are different."
    if error:
        return page(request, "account.html", s, error=error,
                    business_name=await business_name(s) if s.business_id else None)
    await auth.set_password(db, s.user_id, new)          # logs out all sessions
    token = await auth.login(db, s.email, new)
    response = go("/account?ok=password")
    response.set_cookie(COOKIE, token, max_age=auth.SESSION_HOURS * 3600, httponly=True,
                        samesite="lax", secure=request.url.scheme == "https")
    return response


@app.post("/account/phone")
async def save_my_phone(request: Request):
    """This person's own phone: the Call button rings it (instead of the business staff number),
    and calls they dial from it with 0 + number are saved under Calls."""
    s = await session(request)
    form = await posted(request, s)
    raw = str(form.get("phone") or "").strip()
    number = phone.normalize(raw)
    if raw and manualcall.staff_endpoint(number) is None:
        return page(request, "account.html", s, my_phone=raw,
                    error=f"{raw!r} is not a phone we can ring. Use a 10-digit Indian mobile or a softphone (1001-1099).",
                    business_name=await business_name(s) if s.business_id else None)
    await auth.set_phone(db, s.user_id, number if raw else "")
    return go("/account?ok=phone_saved")


# ---- business pages ----------------------------------------------------------------------

CALL_COLUMNS = """id, started_at, ended_at, direction, caller, number, outcome, notes, done_at,
                  message->>'message' AS message_text, message->>'name' AS message_name"""
CALL_FILTERS = {
    "todo": "message IS NOT NULL AND done_at IS NULL",      # messages nobody has dealt with yet
    "messages": "message IS NOT NULL",
    "booked": "outcome = 'booked'",
    "outbound": "direction IN ('outbound', 'manual')",
}
CALL_TABS = [("all", "All calls"), ("todo", "To call back"), ("messages", "Messages"), ("booked", "Booked"),
             ("outbound", "Outgoing")]


def _call_where(show: str, q: str) -> tuple[str, list]:
    """SQL WHERE for the Calls list: a tab, plus a search in numbers, names, messages and notes."""
    conds, args = [], []
    if show in CALL_FILTERS:
        conds.append(CALL_FILTERS[show])
    q = q.strip()[:100]
    if q:
        args.append(_like(q))
        n = len(args)
        text = [f"message->>'name' ILIKE ${n}", f"message->>'message' ILIKE ${n}", f"notes ILIKE ${n}"]
        digits = re.sub(r"\D", "", q)
        if len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]
        if len(digits) >= 3:
            args.append(f"%{digits}%")
            text.append(f"regexp_replace(coalesce(caller, ''), '[^0-9]', '', 'g') LIKE ${len(args)}")
        conds.append("(" + " OR ".join(text) + ")")
    return ("WHERE " + " AND ".join(conds)) if conds else "", args


@app.get("/")
async def home(request: Request):
    s = await session(request)
    if s.business_id is None:
        return go("/admin")
    now = dt.datetime.now(TZ)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = today - dt.timedelta(days=6)
    async with db.tenant(s.business_id) as conn:
        biz = await conn.fetchrow("SELECT name, max_concurrent_calls FROM businesses")
        stats = await conn.fetchrow(
            """SELECT count(*) FILTER (WHERE started_at >= $1) AS calls_today,
                      count(*) FILTER (WHERE message IS NOT NULL AND done_at IS NULL) AS todo,
                      count(*) FILTER (WHERE started_at >= $2) AS calls_week,
                      count(*) FILTER (WHERE started_at >= $2 AND outcome = 'booked') AS booked_week
               FROM calls""", today, week_start)
        upcoming = await conn.fetchval(
            "SELECT count(*) FROM bookings WHERE status = 'confirmed' AND starts_at >= now()")
        next_bookings = await conn.fetch(
            """SELECT b.starts_at, b.customer_name, b.notes, r.name AS what FROM bookings b
               JOIN resources r ON r.id = b.resource_id
               WHERE b.status = 'confirmed' AND b.starts_at >= now() ORDER BY b.starts_at LIMIT 4""")
        recent = await conn.fetch(f"SELECT {CALL_COLUMNS} FROM calls ORDER BY started_at DESC LIMIT 6")
        numbers = [r["number"] for r in await conn.fetch("SELECT number FROM phone_numbers ORDER BY number")]
        week_rows = await conn.fetch(
            """SELECT (started_at AT TIME ZONE $2)::date AS day,
                      count(*) FILTER (WHERE direction = 'inbound') AS inbound,
                      count(*) FILTER (WHERE direction IN ('outbound', 'manual')) AS outbound
               FROM calls WHERE started_at >= $1 GROUP BY 1""", week_start, config.timezone)
        outcome_rows = {r["outcome"]: r["n"] for r in await conn.fetch(
            "SELECT outcome, count(*) AS n FROM calls WHERE started_at >= $1 GROUP BY 1", week_start)}
    days = charts.last_days(week_rows, today.date())
    main_outcomes = ["completed", "message_taken", "booked", "transferred", "result_saved"]
    outcome_list = [(OUTCOMES[k], outcome_rows.get(k, 0)) for k in main_outcomes]
    other = sum(v for k, v in outcome_rows.items() if k not in main_outcomes)
    if other:
        outcome_list.append(("Other", other))
    greeting = "Good morning" if now.hour < 12 else "Good afternoon" if now.hour < 17 else "Good evening"
    return page(request, "home.html", s, business_name=biz["name"], biz=biz, stats=stats,
                upcoming=upcoming, recent=recent, numbers=numbers, next_bookings=next_bookings,
                week=charts.week_columns(days), days=days, outcomes=charts.hbars(outcome_list),
                greeting=greeting, today=now)


@app.get("/calls")
async def calls(request: Request, show: str = "all", page_no: int = 0, q: str = ""):
    s = await business_session(request)
    page_no = max(page_no, 0)
    show = show if show in CALL_FILTERS else "all"
    where, args = _call_where(show, q)
    n = len(args)
    async with db.tenant(s.business_id) as conn:
        rows = await conn.fetch(
            f"SELECT {CALL_COLUMNS} FROM calls {where} ORDER BY started_at DESC LIMIT ${n + 1} OFFSET ${n + 2}",
            *args, PAGE_SIZE + 1, page_no * PAGE_SIZE)
        staff = await conn.fetchval("SELECT transfer_number FROM agents ORDER BY created_at LIMIT 1")
        todo = await conn.fetchval(f"SELECT count(*) FROM calls WHERE {CALL_FILTERS['todo']}")
    query = {"show": show, **({"q": q.strip()} if q.strip() else {})}
    return page(request, "calls.html", s, business_name=await business_name(s), rows=rows[:PAGE_SIZE],
                show=show, q=q.strip(), page_no=page_no, more=len(rows) > PAGE_SIZE,
                staff=s.phone or staff, todo=todo, tabs=CALL_TABS,
                link=lambda **extra: "/calls?" + urlencode({**query, **extra}),
                csv_link="/calls.csv?" + urlencode(query))


@app.get("/calls.csv")
async def calls_csv(request: Request, show: str = "all", q: str = ""):
    s = await business_session(request)
    where, args = _call_where(show if show in CALL_FILTERS else "all", q)
    async with db.tenant(s.business_id) as conn:
        rows = await conn.fetch(
            f"""SELECT started_at, ended_at, direction, caller, number, outcome, message->>'name' AS mname,
                       message->>'phone' AS mphone, message->>'message' AS mtext, done_at, notes
                FROM calls {where} ORDER BY started_at DESC LIMIT 20000""", *args)
    return csv_file(f"calls-{dt.datetime.now(TZ):%Y-%m-%d}.csv",
                    ["Started", "Length", "Direction", "Customer", "Business number", "Result",
                     "Message from", "Message phone", "Message", "Done", "Notes"],
                    [(r["started_at"], _call_length(r), DIRECTIONS.get(r["direction"], ("", r["direction"]))[1],
                      r["caller"], r["number"], OUTCOMES.get(r["outcome"], r["outcome"]), r["mname"], r["mphone"],
                      r["mtext"], "yes" if r["done_at"] else "", r["notes"]) for r in rows])


@app.post("/calls/dial")
async def dial(request: Request):
    """The Call button: ring this person's phone (or the staff number), then the customer
    (see manualcall.py)."""
    s = await business_session(request)
    form = await posted(request, s)
    customer = phone.normalize(str(form.get("phone") or ""))
    back = safe_back(form.get("back")) or "/calls"
    sep = "&" if "?" in back else "?"
    async with db.tenant(s.business_id) as conn:
        agent = await _agent(conn)
        staff = s.phone or agent["transfer_number"] or ""
        if manualcall.staff_endpoint(staff) is None:
            return go(f"{back}{sep}err=nostaff")
        if manualcall.customer_target(customer) is None:
            return go(f"{back}{sep}err=number")
        if await conn.fetchval("SELECT 1 FROM do_not_call WHERE phone = $1", customer):
            return go(f"{back}{sep}err=dnc")
        business_number = (phone.normalize(config.outbound_caller_id or "")
                           or await conn.fetchval("SELECT number FROM phone_numbers ORDER BY number LIMIT 1"))
        key = str(uuid4())
        call_id = await conn.fetchval(
            """INSERT INTO calls (business_id, agent_id, number, caller, asterisk_id, direction)
               VALUES ($1, $2, $3, $4, $5, 'manual') RETURNING id""",
            s.business_id, agent["id"], business_number, customer, key)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as http:
        problem = await manualcall.ring(http, key, s.business_id, staff, customer)
    if problem:
        async with db.tenant(s.business_id) as conn:
            await conn.execute("UPDATE calls SET outcome = 'manual_failed', ended_at = now() WHERE id = $1", call_id)
        return go(f"/calls/{call_id}?err=phone")
    return go(f"/calls/{call_id}?ok=ringing")


@app.get("/calls/{call_id}")
async def call_detail(request: Request, call_id: UUID):
    s = await business_session(request)
    async with db.tenant(s.business_id) as conn:
        call = await conn.fetchrow("SELECT * FROM calls WHERE id = $1", call_id)
        if call is None:
            raise HTTPException(404)
        bookings = await conn.fetch(
            """SELECT b.*, r.name AS what FROM bookings b JOIN resources r ON r.id = b.resource_id
               WHERE b.call_id = $1 ORDER BY b.starts_at""", call_id)
        contact = await conn.fetchrow(
            """SELECT cc.result, cc.status, cp.id AS campaign_id, cp.name AS campaign
               FROM campaign_contacts cc JOIN campaigns cp ON cp.id = cc.campaign_id
               WHERE cc.call_id = $1""", call_id)
        # The same customer's other calls, newest first.
        history, history_total = [], 0
        if call["caller"]:
            history = await conn.fetch(
                f"""SELECT {CALL_COLUMNS} FROM calls WHERE caller = $1 AND id <> $2
                    ORDER BY started_at DESC LIMIT 8""", call["caller"], call_id)
            history_total = await conn.fetchval(
                "SELECT count(*) FROM calls WHERE caller = $1 AND id <> $2", call["caller"], call_id)
        dnc = bool(call["caller"]) and bool(
            await conn.fetchval("SELECT 1 FROM do_not_call WHERE phone = $1", call["caller"]))
    return page(request, "call.html", s, business_name=await business_name(s), call=call,
                transcript=_json(call["transcript"]) or [], message=_json(call["message"]),
                answers=_json(call["answers"]) or [], bookings=bookings, contact=contact,
                history=history, history_total=history_total, dnc=dnc,
                live=call["ended_at"] is None)


@app.post("/calls/{call_id}/notes")
async def call_notes(request: Request, call_id: UUID):
    s = await business_session(request)
    form = await posted(request, s)
    notes = str(form.get("notes") or "").strip().replace("\r\n", "\n")[:4000]
    async with db.tenant(s.business_id) as conn:
        found = await conn.fetchval("UPDATE calls SET notes = $2 WHERE id = $1 RETURNING id", call_id,
                                    notes or None)
    if found is None:
        raise HTTPException(404)
    return go(f"/calls/{call_id}?ok=note")


@app.post("/calls/{call_id}/done")
async def call_done(request: Request, call_id: UUID):
    """Tick a message as dealt with (called back), or undo it."""
    s = await business_session(request)
    form = await posted(request, s)
    done = form.get("done") == "1"
    async with db.tenant(s.business_id) as conn:
        found = await conn.fetchval(
            """UPDATE calls SET done_at = CASE WHEN $2 THEN coalesce(done_at, now()) END
               WHERE id = $1 AND message IS NOT NULL RETURNING id""", call_id, done)
    if found is None:
        raise HTTPException(404)
    if back := safe_back(form.get("back"), "/calls"):
        return go(back)
    return go(f"/calls/{call_id}?ok={'done' if done else 'undone'}")


@app.get("/bookings")
async def bookings(request: Request, when: str = "upcoming"):
    s = await business_session(request)
    cond = ("b.starts_at >= now() - interval '1 hour' ORDER BY b.starts_at" if when != "past"
            else "b.starts_at < now() ORDER BY b.starts_at DESC")
    tomorrow = dt.datetime.combine(dt.datetime.now(TZ).date() + dt.timedelta(days=1), dt.time(0), TZ)
    async with db.tenant(s.business_id) as conn:
        rows = await conn.fetch(
            f"""SELECT b.*, r.name AS what FROM bookings b JOIN resources r ON r.id = b.resource_id
                WHERE {cond} LIMIT 200""")
        tomorrow_count = await conn.fetchval(
            """SELECT count(*) FROM bookings WHERE status = 'confirmed' AND starts_at >= $1
               AND starts_at < $1 + interval '1 day'""", tomorrow)
        has_resources = await conn.fetchval("SELECT EXISTS (SELECT 1 FROM resources WHERE active)")
    return page(request, "bookings.html", s, business_name=await business_name(s), rows=rows, when=when,
                tomorrow_count=tomorrow_count, has_resources=has_resources)


@app.post("/bookings/{booking_id}/cancel")
async def cancel_booking(request: Request, booking_id: UUID):
    s = await business_session(request)
    await posted(request, s)
    async with db.tenant(s.business_id) as conn:
        await conn.execute("UPDATE bookings SET status = 'cancelled' WHERE id = $1", booking_id)
    return go("/bookings?ok=cancelled")


@app.get("/bookings.csv")
async def bookings_csv(request: Request):
    s = await business_session(request)
    async with db.tenant(s.business_id) as conn:
        rows = await conn.fetch(
            """SELECT b.starts_at, b.ends_at, r.name AS what, b.customer_name, b.customer_phone, b.notes,
                      b.status, b.created_at, b.call_id FROM bookings b JOIN resources r ON r.id = b.resource_id
               ORDER BY b.starts_at DESC LIMIT 20000""")
    return csv_file(f"bookings-{dt.datetime.now(TZ):%Y-%m-%d}.csv",
                    ["Starts", "Ends", "What", "Customer", "Phone", "Notes", "Status", "Booked on", "Booked by"],
                    [(r["starts_at"], r["ends_at"], r["what"], r["customer_name"], r["customer_phone"],
                      r["notes"], r["status"], r["created_at"], "AI on a call" if r["call_id"] else "You")
                     for r in rows])


class _NotBooked(Exception):
    """Undo the whole change (a moved booking keeps its old time)."""

    def __init__(self, result: dict):
        self.result = result


def _not_free(result: dict) -> str:
    free = result.get("free_times_that_day") or []
    if free:
        times = ", ".join(dt.time.fromisoformat(t).strftime("%I:%M %p").lstrip("0") for t in free)
        return f"That time is not free. Free times that day: {times}."
    return "Nothing is free that day (closed, a holiday, already past, or fully booked). Pick another day."


def _booking_when(form) -> tuple[dt.datetime, dt.date]:
    try:
        day = dt.date.fromisoformat(str(form.get("day") or ""))
    except ValueError:
        raise FormError("Pick the date.") from None
    time = str(form.get("time") or "").strip()
    try:
        at = dt.time.fromisoformat(forms.hhmm(time, "Time"))
    except FormError:
        raise FormError("Write the time like 10:30 or 16:00.") from None
    return dt.datetime.combine(day, at, TZ), day


@app.get("/bookings/new")
async def booking_new(request: Request):
    s = await business_session(request)
    async with db.tenant(s.business_id) as conn:
        resources = await bookinglib.list_resources(conn)
    tomorrow = dt.datetime.now(TZ).date() + dt.timedelta(days=1)
    return page(request, "booking_form.html", s, business_name=await business_name(s), resources=resources,
                f={"day": tomorrow.isoformat(), "time": "", "name": "", "phone": request.query_params.get("phone", ""),
                   "notes": "", "resource": ""})


@app.post("/bookings")
async def booking_create(request: Request):
    s = await business_session(request)
    form = await posted(request, s)
    async with db.tenant(s.business_id) as conn:
        resources = await bookinglib.list_resources(conn)
    f = {k: str(form.get(k) or "").strip() for k in ("day", "time", "name", "phone", "notes", "resource")}
    try:
        res = next((r for r in resources if str(r["id"]) == f["resource"]), None)
        if res is None:
            raise FormError("Pick what to book.")
        start, _ = _booking_when(form)
        name = forms.text(form, "name", "Customer name", max_len=120)
        customer = forms.phone_number(form, "phone", "Phone") or ""
        notes = forms.text(form, "notes", "Notes", required=False, max_len=500)
        async with db.tenant(s.business_id) as conn:
            result = await bookinglib.book(conn, s.business_id, res, start, name, customer, notes, None, TZ,
                                           dt.datetime.now(TZ))
        if not result.get("booked"):
            raise FormError(_not_free(result))
    except FormError as e:
        return page(request, "booking_form.html", s, business_name=await business_name(s), resources=resources,
                    f=f, error=str(e))
    return go("/bookings?ok=booked")


async def _booking_row(conn, booking_id: UUID):
    row = await conn.fetchrow(
        """SELECT b.*, r.name AS what FROM bookings b JOIN resources r ON r.id = b.resource_id
           WHERE b.id = $1 AND b.status = 'confirmed'""", booking_id)
    if row is None:
        raise HTTPException(404)
    return row


@app.get("/bookings/{booking_id}/move")
async def booking_move_page(request: Request, booking_id: UUID):
    s = await business_session(request)
    async with db.tenant(s.business_id) as conn:
        b = await _booking_row(conn, booking_id)
    local = b["starts_at"].astimezone(TZ)
    return page(request, "booking_form.html", s, business_name=await business_name(s), move=b,
                f={"day": local.date().isoformat(), "time": local.strftime("%H:%M")})


@app.post("/bookings/{booking_id}/move")
async def booking_move(request: Request, booking_id: UUID):
    """Move a booking to another time: cancel the old one and book the new time together, so if
    the new time is not free nothing changes."""
    s = await business_session(request)
    form = await posted(request, s)
    async with db.tenant(s.business_id) as conn:
        b = await _booking_row(conn, booking_id)
    try:
        start, _ = _booking_when(form)
        try:
            async with db.tenant(s.business_id) as conn:
                res = await conn.fetchrow(
                    "SELECT id, name, slot_minutes, capacity, hours FROM resources WHERE id = $1", b["resource_id"])
                moved = await conn.fetchval(
                    "UPDATE bookings SET status = 'cancelled' WHERE id = $1 AND status = 'confirmed' RETURNING id",
                    booking_id)
                if moved is None:
                    raise HTTPException(404)
                result = await bookinglib.book(conn, s.business_id, dict(res), start, b["customer_name"],
                                               b["customer_phone"], b["notes"], b["call_id"], TZ,
                                               dt.datetime.now(TZ))
                if not result.get("booked"):
                    raise _NotBooked(result)
        except _NotBooked as nb:
            raise FormError(_not_free(nb.result)) from None
    except FormError as e:
        return page(request, "booking_form.html", s, business_name=await business_name(s), move=b,
                    f={"day": str(form.get("day") or ""), "time": str(form.get("time") or "")}, error=str(e))
    return go("/bookings?ok=moved")


REMIND_GOAL = (
    "Remind the customer about their booking tomorrow (what and when are in the customer details). "
    "Say the time clearly and ask if they will come. If yes, thank them and save the result 'will come'. "
    "If they want to cancel or change it, say the business will call them back, and save that in the result.")
REMIND_OPENING = "வணக்கம் {name}! நான் {business}-லிருந்து பேசுகிறேன். நாளை உங்களுக்கு ஒரு booking இருக்கிறது, அதை நினைவூட்ட அழைத்தேன்."


@app.post("/bookings/remind")
async def bookings_remind(request: Request):
    """Make a (paused) AI campaign that calls everyone booked for tomorrow."""
    s = await business_session(request)
    await posted(request, s)
    tomorrow = dt.datetime.now(TZ).date() + dt.timedelta(days=1)
    start = dt.datetime.combine(tomorrow, dt.time(0), TZ)
    async with db.tenant(s.business_id) as conn:
        rows = await conn.fetch(
            """SELECT DISTINCT ON (b.customer_phone) b.customer_phone, b.customer_name, b.starts_at,
                      r.name AS what
               FROM bookings b JOIN resources r ON r.id = b.resource_id
               WHERE b.status = 'confirmed' AND b.starts_at >= $1 AND b.starts_at < $2
               ORDER BY b.customer_phone, b.starts_at""", start, start + dt.timedelta(days=1))
    contacts = []
    for r in rows:
        number = phone.normalize(r["customer_phone"] or "")
        if manualcall.customer_target(number) is None:
            continue
        when = r["starts_at"].astimezone(TZ).strftime("%A %d %B, %I:%M %p")
        contacts.append({"phone": number, "name": r["customer_name"], "details": f"{r['what']} on {when}"})
    if not contacts:
        return go("/bookings?err=noremind")
    agent_id = await main_agent(db, s.business_id)
    biz = await business_name(s)
    cid = await create_campaign(db, s.business_id, agent_id, f"Booking reminders for {tomorrow:%d %b}",
                                REMIND_GOAL, REMIND_OPENING.replace("{business}", biz), contacts,
                                hours="09:00-19:00", attempts=2, retry=60, tz=TZ)
    return go(f"/campaigns/{cid}?ok=remind")


# ---- AI settings ---------------------------------------------------------------------------

async def _agent(conn) -> asyncpg.Record:
    agent = await conn.fetchrow("SELECT * FROM agents ORDER BY created_at LIMIT 1")
    if agent is None:
        raise HTTPException(404, "This business has no AI agent yet.")
    return agent


@app.get("/settings")
async def settings(request: Request):
    s = await business_session(request)
    async with db.tenant(s.business_id) as conn:
        agent = await _agent(conn)
        biz = await conn.fetchrow("SELECT name, notify_email, notify_webhook FROM businesses")
    return page(request, "settings.html", s, business_name=biz["name"], agent=agent,
                ivr=_json(agent["ivr"]) or {}, name=biz["name"], alerts=biz, smtp=bool(config.smtp_host))


@app.post("/settings")
async def save_settings(request: Request):
    s = await business_session(request)
    form = await posted(request, s)
    async with db.tenant(s.business_id) as conn:
        agent = await _agent(conn)
        try:
            name = forms.text(form, "business_name", "Business name", max_len=120)
            greeting = forms.text(form, "greeting", "Greeting", max_len=500)
            instructions = forms.text(form, "instructions", "Business details", max_len=8000)
            transfer = forms.phone_number(form, "transfer_number", "Staff number")
            speaker = forms.integer(form, "voice_speaker", "Voice", 0, 39, required=False)
            ivr = forms.parse_ivr(form)
            email = forms.email(form, "notify_email", "Alert email")
            webhook = forms.webhook(form, "notify_webhook", "Webhook address")
        except FormError as e:
            return page(request, "settings.html", s, business_name=await conn.fetchval(
                "SELECT name FROM businesses"), agent={**dict(agent), **{k: form.get(k) for k in
                ("greeting", "instructions", "transfer_number", "voice_speaker")}},
                ivr=_ivr_from_form(form), name=form.get("business_name"), error=str(e),
                alerts={k: form.get(k) for k in ("notify_email", "notify_webhook")}, smtp=bool(config.smtp_host))
        await conn.execute("UPDATE businesses SET name = $1, notify_email = $2, notify_webhook = $3",
                           name, email, webhook)
        await conn.execute(
            """UPDATE agents SET greeting = $2, instructions = $3, transfer_number = $4,
                      voice_speaker = $5, ivr = $6::jsonb WHERE id = $1""",
            agent["id"], greeting, instructions, transfer, speaker,
            json.dumps(ivr, ensure_ascii=False) if ivr else None)
    return go("/settings?ok=saved")


@app.post("/settings/test-alert")
async def test_alert(request: Request):
    """Send a test alert to the saved email and webhook, and show what happened."""
    s = await business_session(request)
    await posted(request, s)
    result = await notify.alert(db, s.business_id, "test", "Test alert from thunaivi",
                                {"Note": "Alerts work. You will get one like this for each new message and booking."},
                                "/calls")
    if not result:
        return go("/settings?err=noalerts#alerts")
    names = {"email": "Email", "webhook": "Webhook"}
    parts = [f"{names[k]}: {v}" for k, v in result.items()]
    ok = all(v == "sent" for v in result.values())
    biz_name = await business_name(s)
    async with db.tenant(s.business_id) as conn:
        agent = await _agent(conn)
        biz = await conn.fetchrow("SELECT name, notify_email, notify_webhook FROM businesses")
    text = "Test alert " + ("sent. " if ok else "had a problem. ") + " · ".join(parts)
    return page(request, "settings.html", s, business_name=biz_name, agent=agent, ivr=_json(agent["ivr"]) or {},
                name=biz["name"], alerts=biz, smtp=bool(config.smtp_host),
                **({"notice": text} if ok else {"error": text}))


def _ivr_from_form(form) -> dict:
    """Keep what was typed when the form is shown again with an error."""
    return {"menu": form.get("ivr_menu", ""),
            "options": {k: {"say": form.get(f"key_{k}_say", ""), "note": form.get(f"key_{k}_note", ""),
                            "transfer": form.get(f"key_{k}_transfer", "")} for k in "123456789"}}


# ---- call flow builder ----------------------------------------------------------------------

MAX_FLOWS = 50
BLANK_FLOW = {"nodes": [{"id": "start", "type": "start", "x": 40, "y": 160}], "links": []}
# Shown by "Try it" in place of {name}, {details}... (the real values come from the contact list).
SAMPLE_VALUES = {"name": "Raja", "details": "AC service on 10 December, 4 PM", "amount": "4,500",
                 "due_date": "10 December"}


def _flow_templates(biz: str, staff: str | None) -> dict:
    return {"incoming": {k: t for k, t in flowlib.templates(biz, staff).items() if t["for"] == "incoming"},
            "outgoing": {k: t for k, t in flowlib.templates(biz, staff).items() if t["for"] == "outgoing"}}


async def _flow_users(conn, flow_id: UUID) -> list[str]:
    """Names of the campaigns that follow this flow."""
    return [r["name"] for r in await conn.fetch(
        "SELECT name FROM campaigns WHERE flow_id = $1 ORDER BY created_at DESC", flow_id)]


def _flow_page(request, s, biz_name, agent, row, flow_data, incoming, users, *, name=None,
               errors=(), warnings=(), saved=False):
    data = {"flow": flow_data, "types": flowlib.TYPES,
            "templates": flowlib.templates(biz_name, agent["transfer_number"]),
            "staff": agent["transfer_number"] or "",
            # what the phone says when a step's sentence is left empty (for "Try it")
            "defaults": {"goodbye": flowlib.GOODBYE_TA, "hold": flowlib.HOLD_TA, "help": flowlib.HELP_TA,
                         "not_heard": flowlib.NOT_HEARD_TA},
            "placeholders": list(flowlib.PLACEHOLDERS),
            "samples": {**SAMPLE_VALUES, "business": biz_name},
            "errors": list(errors), "warnings": list(warnings)}
    return page(request, "flow.html", s, business_name=biz_name, data=data, flow_id=row["id"],
                flow_name=row["name"] if name is None else name, incoming=incoming, users=users,
                errors=errors, warnings=warnings, saved=saved)


@app.get("/flow")
async def old_flow_page(request: Request):
    """The old single-flow address: open the incoming-calls flow, or the list."""
    s = await business_session(request)
    async with db.tenant(s.business_id) as conn:
        agent = await _agent(conn)
    return go(f"/flows/{agent['flow_id']}" if agent["flow_id"] else "/flows")


@app.get("/flows")
async def flows_list(request: Request):
    return await _flows_page(request, await business_session(request))


async def _flows_page(request, s, error: str | None = None):
    async with db.tenant(s.business_id) as conn:
        agent = await _agent(conn)
        biz = await conn.fetchval("SELECT name FROM businesses")
        rows = await conn.fetch(
            """SELECT f.id, f.name, f.updated_at,
                      (SELECT string_agg(c.name, ', ' ORDER BY c.created_at DESC) FROM campaigns c
                        WHERE c.flow_id = f.id) AS campaigns
               FROM flows f ORDER BY f.updated_at DESC""")
    incoming = agent["flow_id"] if agent["flow_on"] else None
    return page(request, "flows.html", s, business_name=biz, rows=rows, incoming=incoming,
                tpl=_flow_templates(biz, agent["transfer_number"]), error=error)


@app.post("/flows")
async def flow_create(request: Request):
    s = await business_session(request)
    form = await posted(request, s)
    key = str(form.get("template") or "blank")
    async with db.tenant(s.business_id) as conn:
        agent = await _agent(conn)
        biz = await conn.fetchval("SELECT name FROM businesses")
        if await conn.fetchval("SELECT count(*) FROM flows") >= MAX_FLOWS:
            return await _flows_page(request, s, error=f"You can save up to {MAX_FLOWS} call flows. "
                                                       "Delete one you no longer use first.")
        tpl = flowlib.templates(biz, agent["transfer_number"]).get(key)
        name, data = (tpl["title"], tpl["flow"]) if tpl else ("New call flow", BLANK_FLOW)
        fid = await conn.fetchval(
            "INSERT INTO flows (business_id, name, data) VALUES ($1, $2, $3::jsonb) RETURNING id",
            s.business_id, name[:80], json.dumps(data, ensure_ascii=False))
    return go(f"/flows/{fid}")


async def _flow_row(conn, flow_id: UUID):
    row = await conn.fetchrow("SELECT * FROM flows WHERE id = $1", flow_id)
    if row is None:
        raise HTTPException(404)
    return row


@app.get("/flows/{flow_id}")
async def flow_page(request: Request, flow_id: UUID):
    s = await business_session(request)
    async with db.tenant(s.business_id) as conn:
        agent = await _agent(conn)
        biz = await conn.fetchval("SELECT name FROM businesses")
        row = await _flow_row(conn, flow_id)
        users = await _flow_users(conn, flow_id)
    # Unfinished steps (e.g. a template's staff number) are marked by the page itself.
    incoming = agent["flow_on"] and agent["flow_id"] == flow_id
    return _flow_page(request, s, biz, agent, row, _json(row["data"]) or BLANK_FLOW, incoming, users)


@app.post("/flows/{flow_id}")
async def save_flow(request: Request, flow_id: UUID):
    s = await business_session(request)
    form = await posted(request, s)
    use_incoming = form.get("flow_on") == "1"
    name = str(form.get("name") or "").strip()[:80]
    async with db.tenant(s.business_id) as conn:
        agent = await _agent(conn)
        biz = await conn.fetchval("SELECT name FROM businesses")
        row = await _flow_row(conn, flow_id)
        users = await _flow_users(conn, flow_id)
        was_incoming = agent["flow_on"] and agent["flow_id"] == flow_id
        try:
            clean, errors, warnings = flowlib.validate(str(form.get("flow") or ""))
        except flowlib.FlowError as e:
            return _flow_page(request, s, biz, agent, row, _json(row["data"]), was_incoming, users,
                              name=name, errors=[str(e)])
        if not name:
            errors.insert(0, "Give the flow a name (for example: Confirm appointments).")
        if errors:
            # Show the drawing again as it was, so no work is lost.
            return _flow_page(request, s, biz, agent, row, clean, use_incoming, users, name=name,
                              errors=errors, warnings=warnings)
        await conn.execute("UPDATE flows SET name = $2, data = $3::jsonb, updated_at = now() WHERE id = $1",
                           flow_id, name, json.dumps(clean, ensure_ascii=False))
        if use_incoming:
            await conn.execute("UPDATE agents SET flow_id = $2, flow_on = true WHERE id = $1",
                               agent["id"], flow_id)
        elif was_incoming:
            await conn.execute("UPDATE agents SET flow_on = false WHERE id = $1", agent["id"])
    return _flow_page(request, s, biz, agent, {"id": flow_id, "name": name}, clean, use_incoming, users,
                      warnings=warnings, saved=True)


@app.post("/flows/{flow_id}/copy")
async def flow_copy(request: Request, flow_id: UUID):
    s = await business_session(request)
    await posted(request, s)
    async with db.tenant(s.business_id) as conn:
        row = await _flow_row(conn, flow_id)
        if await conn.fetchval("SELECT count(*) FROM flows") >= MAX_FLOWS:
            return await _flows_page(request, s, error=f"You can save up to {MAX_FLOWS} call flows. "
                                                       "Delete one you no longer use first.")
        fid = await conn.fetchval(
            "INSERT INTO flows (business_id, name, data) VALUES ($1, $2, $3) RETURNING id",
            s.business_id, f"Copy of {row['name']}"[:80], row["data"])
    return go(f"/flows/{fid}")


@app.post("/flows/{flow_id}/delete")
async def flow_delete(request: Request, flow_id: UUID):
    s = await business_session(request)
    await posted(request, s)
    async with db.tenant(s.business_id) as conn:
        row = await _flow_row(conn, flow_id)
        users = await _flow_users(conn, flow_id)
        if users:
            return await _flows_page(request, s, error=(
                f"“{row['name']}” is used by the campaign{'s' if len(users) > 1 else ''} "
                f"{', '.join(users[:3])}{'…' if len(users) > 3 else ''}, so it cannot be deleted. "
                "Make a copy if you want to change it for new campaigns."))
        # Incoming calls go back to the greeting from AI receptionist.
        await conn.execute("UPDATE agents SET flow_on = false WHERE flow_id = $1", flow_id)
        await conn.execute("DELETE FROM flows WHERE id = $1", flow_id)
    return go("/flows?ok=deleted")


# ---- bookable things ------------------------------------------------------------------------

@app.get("/resources")
async def resources(request: Request):
    s = await business_session(request)
    return await _resources_page(request, s)


async def _resources_page(request: Request, s: auth.Session, error: str | None = None, holiday=None):
    async with db.tenant(s.business_id) as conn:
        rows = await conn.fetch("SELECT * FROM resources ORDER BY active DESC, name")
        closed = await conn.fetch("SELECT day, note FROM closed_days WHERE day >= $1 ORDER BY day",
                                  dt.datetime.now(TZ).date())
    return page(request, "resources.html", s, business_name=await business_name(s),
                rows=[{**dict(r), "hours": _json(r["hours"])} for r in rows], closed=closed,
                error=error, holiday=holiday or {}, today=dt.datetime.now(TZ).date())


MAX_CLOSED_DAYS = 400


@app.post("/holidays")
async def holiday_add(request: Request):
    """A day the business is closed: the AI says so and takes no bookings, campaigns do not call."""
    s = await business_session(request)
    form = await posted(request, s)
    today = dt.datetime.now(TZ).date()
    try:
        try:
            day = dt.date.fromisoformat(str(form.get("day") or ""))
        except ValueError:
            raise FormError("Pick the date you are closed.") from None
        if not today <= day <= today + dt.timedelta(days=730):
            raise FormError("Pick a date from today up to two years ahead.")
        note = forms.text(form, "note", "Reason", required=False, max_len=80)
        async with db.tenant(s.business_id) as conn:
            if await conn.fetchval("SELECT count(*) FROM closed_days WHERE day >= $1", today) >= MAX_CLOSED_DAYS:
                raise FormError("Too many closed days saved.")
            await conn.execute(
                """INSERT INTO closed_days (business_id, day, note) VALUES ($1, $2, $3)
                   ON CONFLICT (business_id, day) DO UPDATE SET note = EXCLUDED.note""", s.business_id, day, note)
    except FormError as e:
        return await _resources_page(request, s, error=str(e),
                                     holiday={"day": form.get("day", ""), "note": form.get("note", "")})
    return go("/resources?ok=holiday#closed")


@app.post("/holidays/{day}/delete")
async def holiday_delete(request: Request, day: dt.date):
    s = await business_session(request)
    await posted(request, s)
    async with db.tenant(s.business_id) as conn:
        await conn.execute("DELETE FROM closed_days WHERE day = $1", day)
    return go("/resources?ok=holiday_removed#closed")


# ---- do-not-call list ------------------------------------------------------------------------

@app.get("/donotcall")
async def do_not_call_page(request: Request):
    return await _dnc_page(request, await business_session(request))


async def _dnc_page(request: Request, s: auth.Session, error: str | None = None, f=None):
    async with db.tenant(s.business_id) as conn:
        rows = await conn.fetch("SELECT phone, reason, created_at FROM do_not_call ORDER BY created_at DESC")
    return page(request, "donotcall.html", s, business_name=await business_name(s), rows=rows, error=error,
                f=f or {})


@app.post("/donotcall")
async def do_not_call_add(request: Request):
    s = await business_session(request)
    form = await posted(request, s)
    try:
        number = forms.phone_number(form, "phone", "Phone number", required=True)
        reason = forms.text(form, "reason", "Reason", required=False, max_len=200)
    except FormError as e:
        return await _dnc_page(request, s, error=str(e), f={k: form.get(k, "") for k in ("phone", "reason")})
    async with db.tenant(s.business_id) as conn:
        await conn.execute(
            """INSERT INTO do_not_call (business_id, phone, reason) VALUES ($1, $2, $3)
               ON CONFLICT (business_id, phone) DO UPDATE SET reason = coalesce(EXCLUDED.reason, do_not_call.reason)""",
            s.business_id, number, reason or None)
        # People still waiting in a campaign are skipped from now on.
        await conn.execute(
            """UPDATE campaign_contacts SET status = 'do_not_call', result = 'On your do-not-call list',
                      updated_at = now()
               WHERE phone = $1 AND status = 'pending'""", number)
    if back := safe_back(form.get("back"), "/calls/"):
        return go(f"{back}?ok=dnc_added")
    return go("/donotcall?ok=dnc_added")


@app.post("/donotcall/remove")
async def do_not_call_remove(request: Request):
    s = await business_session(request)
    form = await posted(request, s)
    async with db.tenant(s.business_id) as conn:
        await conn.execute("DELETE FROM do_not_call WHERE phone = $1", str(form.get("phone") or ""))
    return go("/donotcall?ok=dnc_removed")


@app.get("/resources/new")
@app.get("/resources/{resource_id}")
async def resource_form(request: Request, resource_id: UUID | None = None):
    s = await business_session(request)
    res = {"name": "", "slot_minutes": 60, "capacity": 1, "active": True,
           "hours": {d: [["10:00", "18:00"]] for d in WEEKDAY_KEYS[:6]}}
    if resource_id:
        async with db.tenant(s.business_id) as conn:
            row = await conn.fetchrow("SELECT * FROM resources WHERE id = $1", resource_id)
        if row is None:
            raise HTTPException(404)
        res = {**dict(row), "hours": _json(row["hours"])}
    return page(request, "resource_form.html", s, business_name=await business_name(s), res=res,
                hours_text={d: forms.format_hours(res["hours"].get(d)) for d in WEEKDAY_KEYS})


@app.post("/resources")
async def save_resource(request: Request):
    s = await business_session(request)
    form = await posted(request, s)
    resource_id = str(form.get("id") or "")
    try:
        name = forms.text(form, "name", "Name", max_len=100)
        slot = forms.integer(form, "slot_minutes", "Slot length", 5, 480)
        capacity = forms.integer(form, "capacity", "Bookings per slot", 1, 1000)
        hours = {d: forms.parse_hours(str(form.get(f"hours_{d}", "")), d) for d in WEEKDAY_KEYS}
        rid = UUID(resource_id) if resource_id else None
    except (FormError, ValueError) as e:
        res = {"id": resource_id or None, "name": form.get("name", ""), "slot_minutes": form.get("slot_minutes"),
               "capacity": form.get("capacity"), "active": bool(form.get("active"))}
        return page(request, "resource_form.html", s, business_name=await business_name(s), res=res,
                    hours_text={d: form.get(f"hours_{d}", "") for d in WEEKDAY_KEYS}, error=str(e))
    values = (name, slot, capacity, json.dumps(hours), bool(form.get("active")))
    async with db.tenant(s.business_id) as conn:
        if rid:
            await conn.execute(
                """UPDATE resources SET name = $2, slot_minutes = $3, capacity = $4, hours = $5::jsonb,
                          active = $6 WHERE id = $1""", rid, *values)
        else:
            await conn.execute(
                """INSERT INTO resources (business_id, name, slot_minutes, capacity, hours, active)
                   VALUES ($1, $2, $3, $4, $5::jsonb, $6)""", s.business_id, *values)
    return go("/resources?ok=saved")


# ---- campaigns ---------------------------------------------------------------------------------

@app.get("/campaigns")
async def campaigns(request: Request):
    return await _campaigns_page(request, await business_session(request))


async def _campaigns_page(request: Request, s: auth.Session, error: str | None = None):
    async with db.tenant(s.business_id) as conn:
        rows = await conn.fetch(
            """SELECT c.id, c.name, c.goal, c.status, c.kind, c.created_at, count(cc.id) AS people,
                      (SELECT f.name FROM flows f WHERE f.id = c.flow_id) AS flow_name,
                      count(cc.id) FILTER (WHERE cc.status IN ('done', 'do_not_call')) AS reached,
                      count(cc.id) FILTER (WHERE cc.status IN ('pending', 'calling', 'answered')) AS left_to_call,
                      sum(cc.amount) AS due_total,
                      sum(cc.amount) FILTER (WHERE cc.pay_status IN ('paid', 'promised')) AS settled_total
               FROM campaigns c LEFT JOIN campaign_contacts cc ON cc.campaign_id = c.id
               GROUP BY c.id ORDER BY c.created_at DESC LIMIT 100""")
        status_rows = await conn.fetch(
            "SELECT campaign_id, status, count(*) AS n FROM campaign_contacts GROUP BY 1, 2")
    counts: dict = {}
    for r in status_rows:
        counts.setdefault(r["campaign_id"], {})[r["status"]] = r["n"]
    return page(request, "campaigns.html", s, business_name=await business_name(s), rows=rows,
                counts=counts, error=error)


async def _flow_choices(s) -> list:
    async with db.tenant(s.business_id) as conn:
        return await conn.fetch("SELECT id, name FROM flows ORDER BY updated_at DESC")


@app.get("/campaigns/new")
async def campaign_new(request: Request):
    s = await business_session(request)
    kind = "payment" if request.query_params.get("kind") == "payment" else "general"
    flow_id = request.query_params.get("flow", "")
    return page(request, "campaign_new.html", s, business_name=await business_name(s),
                flows=await _flow_choices(s),
                f={"kind": kind, "start": "10:00", "end": "19:00", "parallel": 1, "attempts": 2, "retry": 120,
                   "pay_days": DEFAULT_PAY_DAYS, "how": "flow" if flow_id else "ai", "flow_id": flow_id})


@app.post("/campaigns")
async def campaign_create(request: Request):
    s = await business_session(request)
    form = await posted(request, s)
    kind = "payment" if form.get("kind") == "payment" else "general"
    use_flow = kind == "general" and form.get("how") == "flow"
    pay_days, pay_how, flow_id = [], None, None
    try:
        name = forms.text(form, "name", "Campaign name", max_len=120)
        if use_flow:
            goal = opening = ""
            try:
                flow_id = UUID(str(form.get("flow_id") or ""))
            except ValueError:
                raise FormError("Pick the call flow the calls should follow.") from None
            async with db.tenant(s.business_id) as conn:
                flow_data = await conn.fetchval("SELECT data FROM flows WHERE id = $1", flow_id)
            if flow_data is None:
                raise FormError("Pick the call flow the calls should follow.")
            if flowlib.load(flow_data) is None:
                raise FormError("That call flow has unfinished steps. Open it from Call flows, fix the "
                                "steps marked in red, press Save, then create the campaign again.")
        else:
            needed = kind == "general"
            goal = forms.text(form, "goal", "Goal", max_len=2000, required=needed)
            opening = forms.text(form, "opening", "Opening sentence", max_len=500, required=needed)
        start = forms.hhmm(str(form.get("start", "")), "Calling hours from")
        end = forms.hhmm(str(form.get("end", "")), "Calling hours to", allow_24=True)
        if start >= end:
            raise FormError("Calling hours: the start must be before the end.")
        if kind == "payment":
            if start < "08:00" or end > "19:00":
                raise FormError("Payment reminders may only call between 08:00 and 19:00 "
                                "(RBI fair-practice rule for dues).")
            try:
                pay_days = sorted({int(d) for d in form.getlist("pay_day") if int(d) in PAY_DAY_CHOICES})
            except ValueError:
                pay_days = []
            if not pay_days:
                raise FormError("Pick at least one day to call (for example, on the due date).")
            pay_how = forms.text(form, "pay_how", "How to pay", max_len=1000)
            goal = goal or PAYMENT_GOAL
            opening = opening or PAYMENT_OPENING.replace("{business}", await business_name(s))
        parallel = forms.integer(form, "parallel", "Calls at the same time", 1, 20)
        attempts = forms.integer(form, "attempts", "Tries per person", 1, 5)
        retry = forms.integer(form, "retry", "Minutes between tries", 10, 1440)
        contacts_text = str(form.get("contacts_text") or "")
        upload = form.get("contacts_file")
        if upload is not None and getattr(upload, "filename", ""):
            data = await upload.read(MAX_UPLOAD + 1)
            if len(data) > MAX_UPLOAD:
                raise FormError("The file is too big (max 2 MB).")
            contacts_text = data.decode("utf-8-sig", errors="replace") + "\n" + contacts_text
        contacts, problems = parse_contacts(contacts_text, payment=kind == "payment")
        if not contacts:
            what = "a phone number, amount and due date" if kind == "payment" else "a phone number"
            raise FormError(f"Add at least one person with {what} (upload a CSV or paste the list)."
                            + (f" Problems: {'; '.join(problems[:5])}" if problems else ""))
        agent_id = await main_agent(db, s.business_id)
        if agent_id is None:
            raise FormError("This business has no AI agent yet.")
    except FormError as e:
        f = {k: form.get(k, "") for k in ("name", "goal", "opening", "start", "end", "parallel",
                                           "attempts", "retry", "contacts_text", "pay_how", "flow_id")}
        f["kind"] = kind
        f["how"] = "flow" if form.get("how") == "flow" else "ai"
        f["pay_days"] = [int(d) for d in form.getlist("pay_day") if d.lstrip("-").isdigit()]
        return page(request, "campaign_new.html", s, business_name=await business_name(s), f=f,
                    flows=await _flow_choices(s), error=str(e))
    cid = await create_campaign(db, s.business_id, agent_id, name, goal, opening, contacts,
                                parallel=parallel, hours=f"{start}-{end}", attempts=attempts, retry=retry,
                                kind=kind, pay_days=pay_days, pay_how=pay_how, tz=TZ, flow_id=flow_id)
    return await _campaign_page(request, s, cid, problems=problems, created=len(contacts))


@app.post("/campaigns/test-call")
async def test_call(request: Request):
    s = await business_session(request)
    form = await posted(request, s)
    raw = str(form.get("phone", "")).strip()
    number = phone.normalize(raw)
    if not (number.startswith("+") or phone.is_staff_extension(number)):
        return await _campaigns_page(request, s, error=f"{raw!r} is not a phone number.")
    agent_id = await main_agent(db, s.business_id)
    goal = ("This is a test call from the business's own dashboard. Greet them, say this is a test "
            "of the AI calling system, ask if they can hear you clearly, then end the call politely.")
    opening = "வணக்கம்! இது உங்கள் AI உதவியாளரின் test call. நான் பேசுவது தெளிவாக கேட்கிறதா?"
    await create_campaign(db, s.business_id, agent_id, f"Test call to {number}", goal, opening,
                          [{"phone": number, "name": None, "details": None}],
                          hours="00:00-24:00", attempts=1, status="running")
    return go("/campaigns?ok=calling")


@app.get("/campaigns/{campaign_id}")
async def campaign_detail(request: Request, campaign_id: UUID):
    return await _campaign_page(request, await business_session(request), campaign_id)


async def _campaign_page(request: Request, s: auth.Session, campaign_id: UUID,
                         problems: list | None = None, created: int | None = None):
    async with db.tenant(s.business_id) as conn:
        camp = await conn.fetchrow(
            """SELECT c.*, f.name AS flow_name FROM campaigns c LEFT JOIN flows f ON f.id = c.flow_id
               WHERE c.id = $1""", campaign_id)
        if camp is None:
            raise HTTPException(404)
        contacts = await conn.fetch(
            """SELECT id, phone, name, details, status, attempts, result, call_id, updated_at, amount,
                      due_date, pay_status, promise_date, next_attempt_at
               FROM campaign_contacts WHERE campaign_id = $1
               ORDER BY due_date NULLS LAST, updated_at DESC, phone""", campaign_id)
    counts = {}
    for c in contacts:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    money = None
    if camp["kind"] == "payment":
        today = dt.datetime.now(TZ).date()
        money = {"due": 0, "paid": 0, "promised": 0, "attention": 0, "missed": set()}
        for c in contacts:
            money["due"] += c["amount"] or 0
            if c["pay_status"] in ("paid", "promised"):
                money[c["pay_status"]] += c["amount"] or 0
            if c["pay_status"] == "promised" and c["promise_date"] and c["promise_date"] < today:
                money["missed"].add(c["id"])
            if c["pay_status"] in ("cannot_pay", "dispute") or c["id"] in money["missed"]:
                money["attention"] += 1
    return page(request, "campaign.html", s, business_name=await business_name(s), camp=camp,
                contacts=contacts, counts=counts, problems=problems or [], created=created, money=money)


@app.get("/campaigns/{campaign_id}/people.csv")
async def campaign_csv(request: Request, campaign_id: UUID):
    s = await business_session(request)
    async with db.tenant(s.business_id) as conn:
        camp = await conn.fetchrow("SELECT name, kind FROM campaigns WHERE id = $1", campaign_id)
        if camp is None:
            raise HTTPException(404)
        rows = await conn.fetch(
            """SELECT phone, name, details, status, attempts, result, amount, due_date, pay_status, promise_date,
                      updated_at FROM campaign_contacts WHERE campaign_id = $1
               ORDER BY due_date NULLS LAST, phone""", campaign_id)
    header = ["Phone", "Name", "Details", "Status", "Tries", "Answer", "Last update"]
    payment = camp["kind"] == "payment"
    if payment:
        header += ["Amount (Rs)", "Due date", "Payment", "Promised by"]
    out = []
    for r in rows:
        line = [r["phone"], r["name"], r["details"], CONTACT_STATUS.get(r["status"], r["status"]), r["attempts"],
                r["result"], r["updated_at"]]
        if payment:
            line += [rupees(r["amount"]) if r["amount"] is not None else "", r["due_date"],
                     PAY_STATUS.get(r["pay_status"], r["pay_status"]), r["promise_date"]]
        out.append(line)
    safe = re.sub(r"[^A-Za-z0-9]+", "-", camp["name"]).strip("-")[:40] or "campaign"
    return csv_file(f"{safe}.csv", header, out)


@app.post("/campaigns/{campaign_id}/people/{contact_id}/{action}")
async def contact_action(request: Request, campaign_id: UUID, contact_id: UUID, action: str):
    """Payment reminders: the owner marks someone as paid, or asks the AI to call them again."""
    s = await business_session(request)
    await posted(request, s)
    if action not in ("paid", "again"):
        raise HTTPException(404)
    async with db.tenant(s.business_id) as conn:
        if action == "paid":
            # A call in progress finishes normally; contact_finished then sees 'paid' and stops.
            done = await conn.fetchval(
                """UPDATE campaign_contacts SET pay_status = 'paid', updated_at = now(),
                          result = COALESCE(result || ' · ', '') || 'Marked paid by you',
                          status = CASE WHEN status IN ('calling', 'answered') THEN status ELSE 'done' END
                   WHERE id = $1 AND campaign_id = $2 RETURNING id""", contact_id, campaign_id)
        else:
            done = await conn.fetchval(
                """UPDATE campaign_contacts SET status = 'pending', attempts = 0, pay_status = NULL,
                          next_attempt_at = now(), updated_at = now()
                   WHERE id = $1 AND campaign_id = $2 AND status NOT IN ('calling', 'answered', 'do_not_call')
                   RETURNING id""", contact_id, campaign_id)
            if done:
                await conn.execute(
                    "UPDATE campaigns SET status = 'running' WHERE id = $1 AND status = 'finished'", campaign_id)
    if done is None:
        raise HTTPException(404)
    return go(f"/campaigns/{campaign_id}?ok={action}")


@app.post("/campaigns/{campaign_id}/{action}")
async def campaign_action(request: Request, campaign_id: UUID, action: str):
    s = await business_session(request)
    await posted(request, s)
    if action not in ("start", "pause"):
        raise HTTPException(404)
    async with db.tenant(s.business_id) as conn:
        await conn.execute(
            "UPDATE campaigns SET status = $2 WHERE id = $1 AND status <> 'finished'",
            campaign_id, "running" if action == "start" else "paused")
    return go(f"/campaigns/{campaign_id}?ok={'started' if action == 'start' else 'paused'}")


# ---- platform admin ------------------------------------------------------------------------------

@app.get("/admin")
async def admin(request: Request):
    s = await admin_session(request)
    async with db.pool.acquire() as conn:
        rows = await conn.fetch("SELECT * FROM admin_businesses()")
    return page(request, "admin.html", s, rows=rows)


def _admin_page(request, s, rows, **ctx):
    return page(request, "admin.html", s, rows=rows, **ctx)


async def _all_businesses():
    async with db.pool.acquire() as conn:
        return await conn.fetch("SELECT * FROM admin_businesses()")


async def _add_number(business_id: UUID, raw: str) -> str:
    number = phone.normalize(raw)
    if not forms._NUMBER.match(number):
        raise FormError(f"{raw!r} is not a phone number.")
    if phone.is_staff_extension(number):
        raise FormError("1000-1099 are staff phones, not business numbers.")
    if await db.resolve_number(number):
        raise FormError(f"{number} already belongs to a business.")
    agent_id = await main_agent(db, business_id)
    async with db.tenant(business_id) as conn:
        await conn.execute("INSERT INTO phone_numbers (number, business_id, agent_id) VALUES ($1, $2, $3)",
                           number, business_id, agent_id)
    return number


async def _new_owner(business_id: UUID, email: str) -> str:
    if "@" not in email or len(email) > 200:
        raise FormError("Write a valid email for the owner's login.")
    password = auth.new_password()
    try:
        await auth.create_user(db, business_id, email, password)
    except asyncpg.UniqueViolationError:
        raise FormError(f"{email} already has a login.") from None
    return password


@app.post("/admin/businesses")
async def admin_create_business(request: Request):
    s = await admin_session(request)
    form = await posted(request, s)
    try:
        name = forms.text(form, "name", "Business name", max_len=120)
        limit = forms.integer(form, "max_calls", "Calls at the same time", 1, 50)
        raw_number = str(form.get("number") or "").strip()
        email = str(form.get("owner_email") or "").strip().lower()
        if raw_number and (await db.resolve_number(phone.normalize(raw_number))):
            raise FormError(f"{raw_number} already belongs to a business.")
    except FormError as e:
        return _admin_page(request, s, await _all_businesses(), error=str(e))
    business_id = uuid4()
    async with db.tenant(business_id) as conn:
        await conn.execute("INSERT INTO businesses (id, name, max_concurrent_calls) VALUES ($1, $2, $3)",
                           business_id, name, limit)
        await conn.execute(
            """INSERT INTO agents (business_id, name, greeting, instructions)
               VALUES ($1, 'Receptionist', $2, $3)""",
            business_id, f"வணக்கம்! {name}-க்கு அழைத்ததற்கு நன்றி. நான் உங்களுக்கு எப்படி உதவ முடியும்?",
            f"You answer calls for {name}.\nFacts:\n- Timings: (add)\n- Address: (add)\n"
            "- Services and prices: (add)")
    secret, errors = None, []
    try:
        if raw_number:
            await _add_number(business_id, raw_number)
        if email:
            secret = (email, await _new_owner(business_id, email))
    except FormError as e:
        errors.append(str(e))
    return _admin_page(request, s, await _all_businesses(), secret=secret,
                       error=" ".join(errors) or None, created=name)


@app.post("/admin/businesses/{business_id}/{action}")
async def admin_business_action(request: Request, business_id: UUID, action: str):
    s = await admin_session(request)
    form = await posted(request, s)
    secret = None
    try:
        if action == "number":
            await _add_number(business_id, str(form.get("number", "")))
        elif action == "owner":
            email = str(form.get("email", "")).strip().lower()
            secret = (email, await _new_owner(business_id, email))
        elif action == "limit":
            limit = forms.integer(form, "max_calls", "Calls at the same time", 1, 50)
            async with db.tenant(business_id) as conn:
                await conn.execute("UPDATE businesses SET max_concurrent_calls = $1", limit)
        elif action == "open":
            await auth.act_as(db, s.token, business_id)
            return go("/")
        else:
            raise HTTPException(404)
    except FormError as e:
        return _admin_page(request, s, await _all_businesses(), error=str(e))
    if secret:
        return _admin_page(request, s, await _all_businesses(), secret=secret)
    return go(f"/admin?ok={action}")


@app.post("/admin/close")
async def admin_close(request: Request):
    s = await admin_session(request)
    await posted(request, s)
    await auth.act_as(db, s.token, None)
    return go("/admin")


@app.post("/admin/reset-password")
async def admin_reset_password(request: Request):
    s = await admin_session(request)
    form = await posted(request, s)
    email = str(form.get("email", "")).strip().lower()
    async with db.pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM auth_user_by_email($1)", email)
    if row is None:
        return _admin_page(request, s, await _all_businesses(), error=f"No login for {email}.")
    password = auth.new_password()
    await auth.set_password(db, row["user_id"], password)
    return _admin_page(request, s, await _all_businesses(), secret=(email, password))


# ---- test call in the browser (browsercall.py) ------------------------------------------------

async def _test_number(s: auth.Session) -> str | None:
    async with db.tenant(s.business_id) as conn:
        return await conn.fetchval("SELECT number FROM phone_numbers ORDER BY number LIMIT 1")


@app.get("/try")
async def try_call_page(request: Request):
    s = await business_session(request)
    return page(request, "try.html", s, business_name=await business_name(s),
                number=await _test_number(s), minutes=max(1, config.max_call_seconds // 60),
                silence=config.turn_end_silence)


@app.websocket("/try/ws")
async def try_call_socket(ws: WebSocket):
    s = await auth.get_session(db, ws.cookies.get(COOKIE))
    if s is None or s.business_id is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    # First message: the page's CSRF token, so another website cannot start calls with
    # the user's login.
    try:
        hello = json.loads(await asyncio.wait_for(ws.receive_text(), 10))
    except (asyncio.TimeoutError, WebSocketDisconnect, KeyError, ValueError):
        await ws.close(code=4400)
        return
    if not isinstance(hello, dict) or not hmac.compare_digest(str(hello.get("csrf", "")), s.csrf):
        await ws.close(code=4403)
        return

    async def tell(event: dict):
        try:
            await ws.send_json(event)
        except (WebSocketDisconnect, RuntimeError):
            pass

    number = await _test_number(s)
    if not number:
        await tell({"event": "error", "text": "This business has no phone number yet. The admin adds one."})
        await ws.close()
        return
    call_id = f"web-{uuid4().hex}"
    query = {"did": number, "caller": "", "call_id": call_id, "src": "", "biz": "", "contact": "",
             "transfer_failed": "0"}
    try:
        how = await browsercall.relay(ws, config.app_url, query, config.max_call_seconds + 30)
    except (WebSocketDisconnect, RuntimeError):
        how = "caller"
    if how == "noapp":
        await tell({"event": "error", "text": "The call app is not running. Ask the admin to check the server."})
        await ws.close()
        return
    transfer = await browsercall.next_step(config.app_url, call_id) if how == "ai" else None
    async with db.tenant(s.business_id) as conn:
        saved = await conn.fetchval("SELECT id FROM calls WHERE asterisk_id = $1", call_id)
    await tell({"event": "end", "by": how, "transfer": transfer,
                "call": f"/calls/{saved}" if saved else None})
    try:
        await ws.close()
    except RuntimeError:
        pass


@app.get("/health")
async def health():
    return Response("ok")
