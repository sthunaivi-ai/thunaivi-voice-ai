"""Phone number helpers (India-first).

Numbers are stored in one form, E.164 ("+919876543210"), whatever form the phone company or a
person writes them in. Short test numbers like "100" and staff extensions like "1002" stay as-is.
"""
from __future__ import annotations

import re

from .config import config

_STAFF_EXT = re.compile(r"^10\d\d$")


def normalize(number: str | None, country: str = "91") -> str:
    s = re.sub(r"[\s\-().]", "", number or "")
    if not s:
        return ""
    if s.startswith("+"):
        return "+" + re.sub(r"\D", "", s)
    if not s.isdigit():
        return s                                   # e.g. a SIP username: leave alone
    if s.startswith("00"):
        return "+" + s[2:]
    if len(s) == 10 and s[0] in "6789":            # Indian mobile
        return f"+{country}{s}"
    if len(s) == 11 and s[0] == "0":               # 0 + mobile, or 0 + STD code + landline
        return f"+{country}{s[1:]}"
    if len(s) == 12 and s.startswith(country):
        return "+" + s
    return s


def is_staff_extension(number: str) -> bool:
    """1000-1099 are softphones on this server (1002 = staff), not phone-company numbers."""
    return bool(_STAFF_EXT.match(number or ""))


def dial_string(number: str, fmt: str | None = None) -> str:
    """The number in the form the SIP provider wants (TRUNK_DIAL_FORMAT):
    e164 = +919876543210, 91 = 919876543210, 0 = 09876543210, 10 = 9876543210."""
    fmt = fmt or config.trunk_dial_format
    n = normalize(number)
    if not (n.startswith("+91") and len(n) == 13):     # foreign or unusual number
        return "00" + n[1:] if n.startswith("+") and fmt != "e164" else n
    local = n[3:]
    return {"e164": n, "91": "91" + local, "0": "0" + local, "10": local}.get(fmt, n)


def asterisk_target(number: str) -> str:
    """What the dialplan should dial: a staff softphone directly, anything else via the trunk."""
    return number if is_staff_extension(number) else dial_string(number)
