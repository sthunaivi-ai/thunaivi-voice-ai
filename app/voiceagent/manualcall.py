"""Click to call: a person calls a customer from the dashboard.

1. The dashboard asks Asterisk (ARI) to ring the staff phone first ([click-to-call-staff] in
   asterisk/extensions.conf).
2. When staff pick up, Asterisk rings the customer through the phone company ([click-to-call]),
   showing the business number. A staff extension (1001-1099) is rung directly, for testing.
3. When it ends, Asterisk tells the app (GET /manual/<business>/<call>/done?status=...), which
   saves the result on the call (calls.direction = 'manual').
"""
from __future__ import annotations

from uuid import UUID

import aiohttp
from loguru import logger

from . import phone
from .config import config

# Asterisk's DIALSTATUS -> calls.outcome. "STAFF_..." = the staff phone itself was not answered.
OUTCOMES = {"ANSWER": "manual_talked", "NOANSWER": "manual_no_answer", "CANCEL": "manual_no_answer",
            "BUSY": "manual_busy"}
STAFF_RING_SECS = 30


def outcome(status: str) -> str:
    status = (status or "").upper()
    if status.startswith("STAFF_"):
        return "manual_missed"
    return OUTCOMES.get(status, "manual_failed")


def customer_target(number: str) -> str | None:
    """What [click-to-call] dials: a 10-digit Indian number, or a staff extension (for tests).
    None = not a number we may call (only Indian numbers go out)."""
    n = phone.normalize(number)
    if phone.is_staff_extension(n):
        return n
    if n.startswith("+91") and len(n) == 13 and n[3] in "123456789":
        return n[3:]
    return None


def staff_endpoint(number: str) -> str | None:
    """How Asterisk rings the staff phone: a softphone directly, a mobile through the phone company."""
    n = phone.normalize(number)
    if phone.is_staff_extension(n):
        return f"PJSIP/{n}"
    if customer_target(n):
        return f"PJSIP/{phone.dial_string(n)}@trunk"
    return None


async def ring(http: aiohttp.ClientSession, call_key: str, business_id: UUID, staff: str,
               customer: str) -> str | None:
    """Start the call. Returns None when Asterisk accepted it, or a short reason it did not."""
    target, endpoint = customer_target(customer), staff_endpoint(staff)
    if target is None or endpoint is None:
        return "number"
    # The staff phone shows who they are about to call. Through the phone company it has to be
    # the business number instead.
    if phone.is_staff_extension(phone.normalize(staff)):
        shown = phone.normalize(customer)
    else:
        shown = phone.dial_string(config.outbound_caller_id or "")
    params = {
        # /n: keep the Local channel in the call, so the end of the call is reported at the end
        "endpoint": "Local/s@click-to-call-staff/n",
        "context": "click-to-call", "extension": "s", "priority": "1",
        "timeout": str(STAFF_RING_SECS + 15),
    }
    variables = {"_BIZ": str(business_id), "_CALL_KEY": call_key, "_CUSTOMER": target, "_STAFF": endpoint,
                 "_STAFF_RING": str(STAFF_RING_SECS), "_STAFF_CID_NUM": shown,
                 "_STAFF_CID_NAME": f"Call {phone.normalize(customer)}"}
    try:
        async with http.post(f"{config.ari_url}/channels/{call_key}", params=params,
                             json={"variables": variables},
                             auth=aiohttp.BasicAuth(config.ari_user, config.ari_password)) as resp:
            if resp.status == 200:
                return None
            logger.error(f"Asterisk refused the click-to-call: {resp.status} {await resp.text()}")
            return "refused"
    except aiohttp.ClientError as e:
        logger.error(f"Cannot reach Asterisk ARI at {config.ari_url}: {e}")
        return "unreachable"
