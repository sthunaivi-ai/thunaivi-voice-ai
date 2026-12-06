"""Creating campaigns and reading contact lists (shared by the dashboard and the CLI).

Payment reminder campaigns: every contact has an amount and a due date. The campaign has a
list of days relative to the due date (pay_days, e.g. [-3, 0, 3] = 3 days before, on the day,
3 days after). A contact is called on the first of those days that is still ahead; if the call
does not settle it (no answer, not available), the next day in the list is used.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
from decimal import Decimal, InvalidOperation
from uuid import UUID
from zoneinfo import ZoneInfo

from . import phone
from .db import Database

# Days a business can pick for payment reminders (relative to the due date).
PAY_DAY_CHOICES = {-7: "7 days before", -3: "3 days before", -1: "1 day before", 0: "On the due date",
                   1: "1 day after", 3: "3 days after", 7: "7 days after"}
DEFAULT_PAY_DAYS = [-3, 0, 3]
PAYMENT_GOAL = "Remind the customer about their payment due and agree on a date by when they will pay."
PAYMENT_OPENING = "வணக்கம்! நான் {business}-லிருந்து பேசுகிறேன். {name} அவர்களிடம் பேசலாமா?"

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def parse_amount(raw: str) -> Decimal | None:
    """'₹ 2,500', 'Rs. 2500.50', '2500' -> Decimal. None if it is not a positive amount."""
    text = re.sub(r"(?i)^\s*(₹|rs\.?|inr)\s*", "", raw or "").replace(",", "").replace(" ", "")
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0 or value >= Decimal("10000000000"):
        return None
    return value.quantize(Decimal("0.01"))


def parse_due_date(raw: str) -> dt.date | None:
    """2026-12-10, 10-12-2026, 10/12/2026, 10.12.2026 (day first, as written in India),
    10 Dec 2026, 10 December 2026."""
    text = (raw or "").strip()
    try:
        if re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", text):
            return dt.date.fromisoformat("-".join(p.zfill(2) for p in text.split("-")))
        m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})", text)
        if m:
            year = int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
            return dt.date(year, int(m.group(2)), int(m.group(1)))
        m = re.fullmatch(r"(\d{1,2})\s*[- ]?\s*([A-Za-z]{3,9})\.?\s*[- ,]?\s*(\d{4})", text)
        if m and m.group(2)[:3].lower() in _MONTHS:
            return dt.date(int(m.group(3)), _MONTHS[m.group(2)[:3].lower()], int(m.group(1)))
    except ValueError:
        return None
    return None


def parse_contacts(text: str, payment: bool = False) -> tuple[list[dict], list[str]]:
    """CSV with a header row: phone,name,details (name and details optional); payment lists also
    need amount and due_date columns. A plain list of phone numbers, one per line, also works
    for normal campaigns. Returns (contacts, problems)."""
    text = text.lstrip("﻿").strip()
    if not text:
        return [], []
    first = text.splitlines()[0].lower()
    if "phone" not in first:
        text = "phone\n" + text                     # no header: one number per line
    contacts, problems, seen = [], [], set()
    for i, row in enumerate(csv.DictReader(io.StringIO(text)), start=2):
        row = {(k or "").strip().lower().replace(" ", "_"): (v or "").strip() for k, v in row.items() if k}
        raw = row.get("phone", "")
        number = phone.normalize(raw)
        if not number or not (number.startswith("+") or phone.is_staff_extension(number)):
            problems.append(f"line {i}: bad phone number {raw!r}")
            continue
        if number in seen:
            problems.append(f"line {i}: {number} is listed twice")
            continue
        contact = {"phone": number, "name": row.get("name") or None, "details": row.get("details") or None,
                   "amount": None, "due_date": None}
        if payment:
            contact["amount"] = parse_amount(row.get("amount", ""))
            contact["due_date"] = parse_due_date(row.get("due_date") or row.get("due", ""))
            if contact["amount"] is None:
                problems.append(f"line {i}: bad amount {row.get('amount', '')!r}")
                continue
            if contact["due_date"] is None:
                problems.append(f"line {i}: bad due date {row.get('due_date', '')!r} (write it like 10-12-2026)")
                continue
        seen.add(number)
        contacts.append(contact)
    return contacts, problems


def next_call_day(due: dt.date, pay_days: list[int], from_stage: int,
                  after: dt.date) -> tuple[int, dt.date] | None:
    """The first reminder day (1-based stage, date) from `from_stage` on that falls after `after`.
    None when no reminder days are left."""
    for stage in range(from_stage, len(pay_days) + 1):
        day = due + dt.timedelta(days=pay_days[stage - 1])
        if day > after:
            return stage, day
    return None


def first_call(due: dt.date, pay_days: list[int], today: dt.date) -> tuple[int, dt.date]:
    """Where a new contact starts: the first reminder day from today on. If every reminder day is
    already past (the due date was long ago), call once today with the last reminder."""
    found = next_call_day(due, pay_days, 1, today - dt.timedelta(days=1))
    return found or (len(pay_days), today)


def call_time(day: dt.date, window_start: dt.time, tz: ZoneInfo) -> dt.datetime:
    return dt.datetime.combine(day, window_start, tz)


async def create_campaign(db: Database, business_id: UUID, agent_id: UUID, name: str, goal: str,
                          opening: str, contacts: list[dict], *, parallel: int = 1,
                          hours: str = "10:00-19:00", attempts: int = 2, retry: int = 120,
                          status: str = "paused", kind: str = "general",
                          pay_days: list[int] | None = None, pay_how: str | None = None,
                          tz: ZoneInfo | None = None, flow_id: UUID | None = None) -> UUID:
    start, _, end = hours.partition("-")
    if end.strip() in ("24:00", "24:00:00"):     # Python cannot read back a 24:00 time
        end = "23:59:59"
    pay_days = sorted(set(pay_days or [])) if kind == "payment" else []
    tz = tz or ZoneInfo("Asia/Kolkata")
    today = dt.datetime.now(tz).date()
    window_start = dt.time.fromisoformat(start.strip())
    rows = []
    for c in contacts:
        stage, next_at = 1, None
        if kind == "payment":
            stage, day = first_call(c["due_date"], pay_days, today)
            next_at = call_time(day, window_start, tz)
        rows.append((business_id, c["phone"], c["name"], c["details"], c.get("amount"), c.get("due_date"),
                     stage, next_at))
    async with db.tenant(business_id) as conn:
        cid = await conn.fetchval(
            """INSERT INTO campaigns (business_id, agent_id, name, goal, opening, status,
                                      max_parallel, window_start, window_end, max_attempts, retry_minutes,
                                      kind, pay_days, pay_how, flow_id)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8::text::time, $9::text::time, $10, $11, $12, $13, $14,
                       $15)
               RETURNING id""",
            business_id, agent_id, name, goal, opening, status, parallel, start, end, attempts, retry,
            kind, pay_days, pay_how, flow_id if kind != "payment" else None)
        await conn.executemany(
            """INSERT INTO campaign_contacts (business_id, campaign_id, phone, name, details, amount,
                                              due_date, stage, next_attempt_at)
               VALUES ($1, $9, $2, $3, $4, $5, $6, $7, COALESCE($8, now())) ON CONFLICT DO NOTHING""",
            [(*r, cid) for r in rows])
        # People on the business's do-not-call list are listed, but never called.
        await conn.execute(
            """UPDATE campaign_contacts SET status = 'do_not_call', result = 'On your do-not-call list'
               WHERE campaign_id = $1 AND phone IN (SELECT phone FROM do_not_call)""", cid)
    return cid


async def main_agent(db: Database, business_id: UUID) -> UUID | None:
    async with db.tenant(business_id) as conn:
        return await conn.fetchval("SELECT id FROM agents ORDER BY created_at LIMIT 1")


def rupees(amount) -> str:
    """Indian digit grouping: 125000 -> '1,25,000'; paise only when present."""
    value = Decimal(amount).quantize(Decimal("0.01"))
    whole, paise = divmod(int(value * 100), 100)
    digits = str(whole)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        head = ",".join([head[max(i - 2, 0):i] for i in range(len(head), 0, -2)][::-1])
        digits = f"{head},{tail}"
    return f"{digits}.{paise:02d}" if paise else digits
