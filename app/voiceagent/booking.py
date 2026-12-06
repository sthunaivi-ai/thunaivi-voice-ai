"""Generic booking engine: works for any bookable thing (technician, table, stylist, doctor...).

Dates and times are parsed in code, not by the AI: small models are unreliable at
"next Monday" arithmetic, and callers mix Tamil and English.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from uuid import UUID
from zoneinfo import ZoneInfo

import asyncpg

WEEKDAY_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_WEEKDAY_WORDS = {
    0: ["monday", "mon", "திங்கள்", "திங்கட்கிழமை"],
    1: ["tuesday", "tue", "செவ்வாய்", "செவ்வாய்க்கிழமை"],
    2: ["wednesday", "wed", "புதன்", "புதன்கிழமை"],
    3: ["thursday", "thu", "வியாழன்", "வியாழக்கிழமை"],
    4: ["friday", "fri", "வெள்ளி", "வெள்ளிக்கிழமை"],
    5: ["saturday", "sat", "சனி", "சனிக்கிழமை"],
    6: ["sunday", "sun", "ஞாயிறு", "ஞாயிற்றுக்கிழமை"],
}
_DAY_AFTER = ["day after tomorrow", "நாளை மறுநாள்", "நாளன்னைக்கு", "நாளை மறுதினம்"]
_TOMORROW = ["tomorrow", "நாளை", "நாளைக்கு"]
_TODAY = ["today", "இன்று", "இன்னைக்கு", "இன்றைக்கு"]
_PM_WORDS = ["pm", "p.m", "evening", "night", "மாலை", "சாயங்காலம்", "சாயந்திரம்", "இரவு", "ராத்திரி"]
_NOON_WORDS = ["afternoon", "மதியம்"]
_AM_WORDS = ["am", "a.m", "morning", "காலை"]
_MONTH_WORDS = {
    1: ["january", "jan", "ஜனவரி"], 2: ["february", "feb", "பிப்ரவரி"], 3: ["march", "mar", "மார்ச்"],
    4: ["april", "apr", "ஏப்ரல்"], 5: ["may", "மே"], 6: ["june", "jun", "ஜூன்"],
    7: ["july", "jul", "ஜூலை"], 8: ["august", "aug", "ஆகஸ்ட்"],
    9: ["september", "sept", "sep", "செப்டம்பர்"], 10: ["october", "oct", "அக்டோபர்"],
    11: ["november", "nov", "நவம்பர்"], 12: ["december", "dec", "டிசம்பர்"],
}
# Tamil hour words as stems (the word without its last "u" sound), so one stem matches
# "பத்து" (10), "பத்தரை" (10:30) and "பத்தே கால்" (10:15). Patterns, because Whisper spells
# the same spoken word several ways (பதினொரு / பதினோரு / பதினூரு; பன்னிரண்டு / பனிரெண்டு / பன்னெண்டு).
# Order matters: 12 and 11 before the smaller numbers inside them, 9 (ஒன்பது) before 1 (ஒன்று).
_TA_HOURS = [
    (r"ப(?:ன்ன|ன)ி?ரெ?ண்ட", 12), (r"ப(?:ன்ன|ன)ெ?(?:ண்|ன்)ட", 12),
    (r"பதின[ொோூு](?:ன்ற|ண்ண|ன்ன|ரு)", 11),
    (r"பத்த", 10), (r"ஒ(?:ன்|ம்)பத", 9), (r"எட்ட", 8), (r"ஏழ", 7), (r"ஆற", 6),
    (r"ஐந்த|அஞ்ச", 5), (r"நான்க|நால", 4), (r"மூன்ற|மூண", 3),
    (r"இ?ர[ெ]?ண்ட", 2), (r"ஒன்ற|ஒண்ண|ஒன்ன", 1), (r"ஒரு", 1),
]
_TA_HOUR_RE = re.compile("|".join(f"({p})" for p, _ in _TA_HOURS))
_EN_HOURS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
             "eleven", "twelve"]
_EN_HOUR_RE = re.compile(r"\b(" + "|".join(_EN_HOURS) + r")\b")
_TA_WEEKDAYS = ["திங்கள்கிழமை", "செவ்வாய்க்கிழமை", "புதன்கிழமை", "வியாழக்கிழமை",
                "வெள்ளிக்கிழமை", "சனிக்கிழமை", "ஞாயிற்றுக்கிழமை"]


def parse_date(text: str, today: dt.date) -> dt.date | None:
    """'2026-12-07', '07-12-2026', '7/12', 'tomorrow', 'நாளைக்கு', 'monday', 'திங்கள்'..."""
    s = (text or "").strip().lower()
    if not s:
        return None
    if m := re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", s):
        try:
            return dt.date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
    if m := re.search(r"\b(\d{1,2})[/\-.](\d{1,2})(?:[/\-.](\d{2,4}))?\b", s):
        day, month = int(m[1]), int(m[2])
        year = int(m[3]) if m[3] else today.year
        if year < 100:
            year += 2000
        try:
            d = dt.date(year, month, day)
        except ValueError:
            return None
        if not m[3] and d < today:  # "7/1" said in December means next January
            d = d.replace(year=d.year + 1)
        return d
    # "டிசம்பர் 14", "14 december", "Dec 14th" (also what check_availability says back).
    for month, words in _MONTH_WORDS.items():
        for w in words:
            name = rf"\b{w}\b" if w.isascii() else w
            m = (re.search(rf"{name}\.?\s*(\d{{1,2}})(?!\d)", s)
                 or re.search(rf"(?<!\d)(\d{{1,2}})\s*(?:st|nd|rd|th|ஆம் தேதி|ம் தேதி|-ம் தேதி)?\s*{name}", s))
            if m:
                try:
                    d = dt.date(today.year, month, int(m[1]))
                except ValueError:
                    return None
                return d if d >= today else d.replace(year=d.year + 1)
    # Check the longer phrases first ("நாளை மறுநாள்" contains "நாளை").
    if any(w in s for w in _DAY_AFTER):
        return today + dt.timedelta(days=2)
    if any(w in s for w in _TOMORROW):
        return today + dt.timedelta(days=1)
    if any(w in s for w in _TODAY):
        return today
    for weekday, words in _WEEKDAY_WORDS.items():
        # English: whole words only ("sat" must not match "satisfied").
        # Tamil: substring, since names are often joined ("திங்கள்கிழமை").
        if any((re.search(rf"\b{w}\b", s) if w.isascii() else w in s) for w in words):
            ahead = (weekday - today.weekday()) % 7
            return today + dt.timedelta(days=ahead or (7 if "next" in s else 0))
    return None


def _fraction(rest: str, after_stem: bool) -> int:
    """Minutes said after the hour: அரை / half = 30, கால் = 15, முக்கால் = 45."""
    if after_stem:
        if rest.startswith("ரை"):          # பத்தரை = பத்து + அரை
            return 30
        rest = rest[1:] if rest[:1] in ("ு", "ே") else rest   # பத்து / பத்தே
    rest = rest.lstrip("ே ").lstrip()
    for words, minutes in ((("அரை", "thirty", "half"), 30), (("முக்கால்", "forty five", "forty-five"), 45),
                           (("கால்", "fifteen", "quarter"), 15)):
        if rest.startswith(words):
            return minutes
    return 0


def parse_time(text: str) -> dt.time | None:
    """'10', '10:30', '10.30', '4 pm', '16:00', 'மாலை 4', 'காலை 10 மணி', 'பதினொரு மணிக்கு',
    'பத்தரை' (10:30), 'நாலே கால்' (4:15), 'eleven'...
    With no am/pm word, hours 1-7 are taken as afternoon/evening (business hours)."""
    s = (text or "").strip().lower()
    if m := re.search(r"(\d{1,2})(?:[:.](\d{2}))?", s):
        hour, minute, rest = int(m[1]), int(m[2] or 0), s[m.end():]
        if m[2] is None:
            minute = _fraction(rest, after_stem=False)
    else:
        hits = [(w.end(), _TA_HOURS[w.lastindex - 1][1], w[0]) for w in _TA_HOUR_RE.finditer(s)]
        hits += [(w.end(), _EN_HOURS.index(w[1]) + 1, w[1]) for w in _EN_HOUR_RE.finditer(s)]
        if len(hits) > 1:  # "ஒரு பத்து மணிக்கு" = "about ten": ஒரு is not the hour
            hits = [h for h in hits if h[2] != "ஒரு"] or hits
        if not hits:
            return None
        end, hour, word = max(hits)  # the last number said
        minute = _fraction(s[end:], after_stem=not word.isascii() and not word.endswith("ரு"))
    if hour > 23 or minute > 59:
        return None
    if any(w in s for w in _PM_WORDS):
        if hour < 12:
            hour += 12
    elif any(w in s for w in _NOON_WORDS):
        if hour <= 6:
            hour += 12
    elif any(w in s for w in _AM_WORDS):
        if hour == 12:
            hour = 0
    elif 1 <= hour <= 7:
        hour += 12
    return dt.time(hour, minute)


def caller_time(text: str) -> dt.time | None:
    """A time the caller really said in this sentence ("11 மணிக்கு", "பத்தரை", "4:30 pm"), else
    None. Stricter than parse_time: "ஒரு table வேணும்" has the number word ஒரு but no time."""
    s = (text or "").lower()
    if re.search(r"\d{1,2}[:.]\d{2}|\d{1,2}\s*(?:மணி|am\b|pm\b|a\.m|p\.m|o'clock)", s):
        return parse_time(s)
    if "மணி நேர" in s:
        return None
    if "மணி" in s or "அரை" in s or "o'clock" in s or re.search(f"(?:{_TA_HOUR_RE.pattern})ரை", s):
        return parse_time(s)
    return None


def time_hint(text: str) -> str | None:
    """For a caller's sentence with a time in Tamil words ('பதினோரு மணிக்கு'), the same time in
    digits ('காலை 11 மணி'). Small AI models often turn Tamil number words into the wrong hour."""
    s = (text or "").lower()
    if re.search(r"\d", s) or "மணி நேர" in s:     # digits are already clear; "மணி நேரம்" = hours
        return None
    if not ("மணி" in s or "அரை" in s or "o'clock" in s or re.search(f"(?:{_TA_HOUR_RE.pattern})ரை", s)):
        return None
    t = parse_time(s)
    return f"{say_time(t)}, {t:%H:%M}" if t else None


def say_date(day: dt.date, today: dt.date) -> str:
    """Spoken Tamil date: 'நாளை திங்கள்கிழமை' for the next days, else 'திங்கள்கிழமை, டிசம்பர் 14'
    (short, as callers say it). parse_date reads both back."""
    near = {0: "இன்று", 1: "நாளை", 2: "நாளை மறுநாள்"}.get((day - today).days)
    if near:
        return f"{near} {_TA_WEEKDAYS[day.weekday()]}"
    return f"{_TA_WEEKDAYS[day.weekday()]}, {_MONTH_WORDS[day.month][-1]} {day.day}"


def say_time(t: dt.time) -> str:
    """Spoken Tamil time: 'காலை 11 மணி', 'மதியம் 1:30 மணி', 'மாலை 4 மணி' (parse_time reads it back)."""
    part = "காலை" if t.hour < 12 else "மதியம்" if t.hour < 16 else "மாலை" if t.hour < 19 else "இரவு"
    hour = t.hour % 12 or 12
    return f"{part} {hour} மணி" if not t.minute else f"{part} {hour}:{t.minute:02d} மணி"


def nearest(free: list[dt.datetime], wanted: dt.datetime | None, n: int = 3) -> list[dt.datetime]:
    """Up to n free times to offer: the ones closest to what the caller asked, else the first ones."""
    if wanted is None:
        return free[:n]
    return sorted(sorted(free, key=lambda s: abs(s - wanted))[:n])


def _hours_for(resource: dict, day: dt.date) -> list[tuple[dt.time, dt.time]]:
    hours = resource["hours"]
    if isinstance(hours, str):
        hours = json.loads(hours)
    out = []
    for start, end in hours.get(WEEKDAY_KEYS[day.weekday()], []):
        out.append((dt.time.fromisoformat(start), dt.time.fromisoformat(end)))
    return out


def _slots(resource: dict, day: dt.date, tz: ZoneInfo) -> list[dt.datetime]:
    step = dt.timedelta(minutes=resource["slot_minutes"])
    slots = []
    for start, end in _hours_for(resource, day):
        t = dt.datetime.combine(day, start, tz)
        close = dt.datetime.combine(day, end, tz)
        while t + step <= close:
            slots.append(t)
            t += step
    return slots


async def list_resources(conn: asyncpg.Connection) -> list[dict]:
    rows = await conn.fetch(
        "SELECT id, name, slot_minutes, capacity, hours FROM resources WHERE active ORDER BY name")
    return [dict(r) for r in rows]


def pick_resource(resources: list[dict], name: str | None) -> dict | None:
    """Match the caller's words to a resource; with only one resource, use it."""
    if len(resources) == 1 and not name:
        return resources[0]
    n = (name or "").strip().lower()
    if n:
        for r in resources:
            if n in r["name"].lower() or r["name"].lower() in n:
                return r
    return resources[0] if len(resources) == 1 else None


async def closed_note(conn: asyncpg.Connection, day: dt.date) -> str | None:
    """None = open; otherwise the business's holiday note for that day ('' if none)."""
    return await conn.fetchval("SELECT note FROM closed_days WHERE day = $1", day)


async def free_slots(conn: asyncpg.Connection, resource: dict, day: dt.date,
                     tz: ZoneInfo, now: dt.datetime) -> list[dt.datetime]:
    if await closed_note(conn, day) is not None:          # holiday
        return []
    slots = [s for s in _slots(resource, day, tz) if s > now + dt.timedelta(minutes=15)]
    if not slots:
        return []
    step = dt.timedelta(minutes=resource["slot_minutes"])
    taken = await conn.fetch(
        """SELECT starts_at, ends_at FROM bookings
           WHERE resource_id = $1 AND status = 'confirmed' AND starts_at < $3 AND ends_at > $2""",
        resource["id"], slots[0], slots[-1] + step)
    free = []
    for s in slots:
        used = sum(1 for b in taken if b["starts_at"] < s + step and b["ends_at"] > s)
        if used < resource["capacity"]:
            free.append(s)
    return free


async def book(conn: asyncpg.Connection, business_id: UUID, resource: dict, start: dt.datetime,
               name: str, phone: str, notes: str, call_id: UUID | None,
               tz: ZoneInfo, now: dt.datetime) -> dict:
    """Book one slot. Must run inside a transaction (Database.tenant gives one)."""
    # Lock the resource row so two calls can't both take the last free place in a slot.
    await conn.execute("SELECT 1 FROM resources WHERE id = $1 FOR UPDATE", resource["id"])
    free = await free_slots(conn, resource, start.date(), tz, now)
    if start not in free:
        return {"booked": False, "reason": "slot not available",
                "free_times_that_day": [s.strftime("%H:%M") for s in free[:8]]}
    end = start + dt.timedelta(minutes=resource["slot_minutes"])
    booking_id = await conn.fetchval(
        """INSERT INTO bookings (business_id, resource_id, call_id, customer_name, customer_phone,
                                 starts_at, ends_at, notes)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8) RETURNING id""",
        business_id, resource["id"], call_id, name, phone, start, end, notes or None)
    return {"booked": True, "booking_id": str(booking_id), "what": resource["name"],
            "date": start.strftime("%A %d %B %Y"), "time": start.strftime("%I:%M %p")}


def normalize_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    return digits[-10:] if len(digits) >= 10 else digits


async def cancel(conn: asyncpg.Connection, phone: str, day: dt.date | None,
                 tz: ZoneInfo, now: dt.datetime) -> dict:
    """Cancel the caller's next upcoming booking (on `day`, if given)."""
    rows = await conn.fetch(
        """SELECT b.id, b.starts_at, b.customer_phone, r.name FROM bookings b
           JOIN resources r ON r.id = b.resource_id
           WHERE b.status = 'confirmed' AND b.starts_at > $1 ORDER BY b.starts_at""", now)
    want = normalize_phone(phone)
    for r in rows:
        if want and normalize_phone(r["customer_phone"]) == want and (
                day is None or r["starts_at"].astimezone(tz).date() == day):
            await conn.execute("UPDATE bookings SET status = 'cancelled' WHERE id = $1", r["id"])
            local = r["starts_at"].astimezone(tz)
            return {"cancelled": True, "what": r["name"], "date": local.strftime("%A %d %B %Y"),
                    "time": local.strftime("%I:%M %p")}
    return {"cancelled": False, "reason": "no upcoming booking found for this phone number"}
