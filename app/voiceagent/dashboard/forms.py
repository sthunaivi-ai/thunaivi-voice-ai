"""Turning form text into clean values (and back), with simple error messages."""
from __future__ import annotations

import re

from .. import phone
from ..booking import WEEKDAY_KEYS

WEEKDAY_NAMES = dict(zip(WEEKDAY_KEYS, ["Monday", "Tuesday", "Wednesday", "Thursday",
                                        "Friday", "Saturday", "Sunday"]))
_HHMM = re.compile(r"^([01]?\d|2[0-3])[:.]([0-5]\d)$")
_NUMBER = re.compile(r"^\+?[0-9]{2,15}$")


class FormError(ValueError):
    pass


def text(form, name: str, label: str, *, required: bool = True, max_len: int = 500) -> str:
    value = str(form.get(name) or "").strip().replace("\r\n", "\n")
    if required and not value:
        raise FormError(f"{label} is needed.")
    if len(value) > max_len:
        raise FormError(f"{label} is too long (max {max_len} characters).")
    return value


def integer(form, name: str, label: str, lo: int, hi: int, *, required: bool = True) -> int | None:
    raw = str(form.get(name) or "").strip()
    if not raw and not required:
        return None
    try:
        value = int(raw)
    except ValueError:
        raise FormError(f"{label} must be a number.") from None
    if not lo <= value <= hi:
        raise FormError(f"{label} must be between {lo} and {hi}.")
    return value


def hhmm(raw: str, label: str, *, allow_24: bool = False) -> str:
    raw = raw.strip()
    if allow_24 and raw in ("24:00", "24.00"):
        return "24:00"
    m = _HHMM.match(raw)
    if not m:
        raise FormError(f"{label}: write the time like 09:30 or 18:00.")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def phone_number(form, name: str, label: str, *, required: bool = False) -> str | None:
    raw = str(form.get(name) or "").strip()
    if not raw:
        if required:
            raise FormError(f"{label} is needed.")
        return None
    value = phone.normalize(raw)
    if not _NUMBER.match(value):
        raise FormError(f"{label}: {raw!r} is not a phone number.")
    return value


_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_WEBHOOK = re.compile(r"^https://[^\s/?#@]+(/\S*)?$")


def email(form, name: str, label: str) -> str | None:
    value = str(form.get(name) or "").strip()
    if not value:
        return None
    if len(value) > 200 or not _EMAIL.match(value):
        raise FormError(f"{label}: {value!r} is not an email address.")
    return value


def webhook(form, name: str, label: str) -> str | None:
    """An https address on the internet (alerts are POSTed there as JSON)."""
    value = str(form.get(name) or "").strip()
    if not value:
        return None
    if len(value) > 500 or not _WEBHOOK.match(value):
        raise FormError(f"{label}: use a full https:// address, like https://hooks.example.com/abc.")
    return value


def parse_hours(raw: str, day: str) -> list[list[str]]:
    """'10:00-13:00, 14:00-18:00' -> [['10:00','13:00'], ['14:00','18:00']]. Empty = closed."""
    spans = []
    for part in re.split(r"[,;]", raw):
        part = part.strip()
        if not part:
            continue
        if part.lower() in ("closed", "leave", "holiday"):
            return []
        start, sep, end = part.partition("-")
        if not sep:
            raise FormError(f"{WEEKDAY_NAMES[day]}: write hours like 10:00-13:00, 14:00-18:00.")
        start, end = hhmm(start, WEEKDAY_NAMES[day]), hhmm(end, WEEKDAY_NAMES[day])
        if start >= end:
            raise FormError(f"{WEEKDAY_NAMES[day]}: {start} is not before {end}.")
        spans.append([start, end])
    return sorted(spans)


def format_hours(spans) -> str:
    return ", ".join(f"{a}-{b}" for a, b in spans or [])


def parse_ivr(form) -> dict | None:
    menu = text(form, "ivr_menu", "Keypad menu", required=False, max_len=1000)
    options = {}
    for key in "123456789":
        say = text(form, f"key_{key}_say", f"Key {key} reply", required=False, max_len=500)
        note = text(form, f"key_{key}_note", f"Key {key} note", required=False, max_len=500)
        transfer = phone_number(form, f"key_{key}_transfer", f"Key {key} transfer number")
        if not (say or note or transfer):
            continue
        option = {}
        if say:
            option["say"] = say
        if note:
            option["note"] = note
        if transfer:
            option["transfer"] = transfer
        options[key] = option
    if not menu:
        if options:
            raise FormError("Write the keypad menu (what the caller hears), or clear the keys.")
        return None
    return {"menu": menu, "options": options}
