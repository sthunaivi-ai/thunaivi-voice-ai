"""Outbound dialer: places campaign calls through Asterisk.

Every few seconds it takes the next due contact (database function claim_due_contact) and asks
Asterisk, over its REST interface (ARI), to ring the number. When the person answers, Asterisk
runs the normal [ai-agent] dialplan, so the call reaches /ws like an inbound call, with the
contact's id attached. If nobody answers in time, the contact is retried later.
"""
from __future__ import annotations

import asyncio
import datetime as dt
from collections import defaultdict
from uuid import UUID
from zoneinfo import ZoneInfo

import aiohttp
from loguru import logger

from . import phone
from .config import config
from .db import Database

POLL_SECS = 5
ANSWER_GRACE_SECS = 15          # time after ringing ends for the answered call to reach the app
BUSY_RETRY_MINUTES = 1          # business already at its call limit: try again soon


class Dialer:
    def __init__(self, db: Database, http: aiohttp.ClientSession, active_calls: dict[UUID, int]):
        self._db = db
        self._http = http
        self._active_calls = active_calls          # live calls per business (from bot.py)
        self._ringing: dict[UUID, int] = defaultdict(int)
        self._tasks: set[asyncio.Task] = set()

    async def run(self) -> None:
        logger.info("Outbound dialer started")
        while True:
            try:
                await self._place_due_calls()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep dialing after a bad moment
                logger.exception("Dialer error")
            await asyncio.sleep(POLL_SECS)

    async def _place_due_calls(self) -> None:
        now = dt.datetime.now(ZoneInfo(config.timezone))
        while True:
            row = await self._db.claim_due_contact(now.time(), now.date())
            if row is None or row["contact_id"] is None:
                return
            business_id = row["business_id"]
            if self._active_calls[business_id] + self._ringing[business_id] >= row["max_concurrent_calls"]:
                await self._db.contact_not_reached(business_id, row["contact_id"],
                                                   retry_in_minutes=BUSY_RETRY_MINUTES)
                continue
            self._ringing[business_id] += 1
            task = asyncio.create_task(self._call(dict(row)))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _call(self, row: dict) -> None:
        business_id, contact_id = row["business_id"], row["contact_id"]
        try:
            target = phone.asterisk_target(row["phone"])
            endpoint = f"PJSIP/{target}" if phone.is_staff_extension(target) else f"PJSIP/{target}@trunk"
            if not await self._originate(row["asterisk_id"], endpoint, business_id, contact_id, row["phone"]):
                status = await self._db.contact_not_reached(business_id, contact_id, failed=True)
                logger.warning(f"Could not place call to {row['phone']}; contact now {status}")
                return
            logger.info(f"Ringing {row['phone']} ({endpoint}) for contact {contact_id}")
            await asyncio.sleep(config.ring_seconds + ANSWER_GRACE_SECS)
            status = await self._db.contact_not_reached(business_id, contact_id)
            if status:
                logger.info(f"No answer from {row['phone']}; contact now {status}")
        finally:
            self._ringing[business_id] -= 1

    async def _originate(self, channel_id: str, endpoint: str, business_id: UUID,
                         contact_id: UUID, customer: str) -> bool:
        params = {
            "endpoint": endpoint,
            "context": "ai-agent", "extension": "s", "priority": "1",
            "timeout": str(config.ring_seconds),
        }
        if config.outbound_caller_id:
            params["callerId"] = phone.dial_string(config.outbound_caller_id)
        body = {"variables": {"CUSTOMER": customer, "BUSINESS_ID": str(business_id),
                              "CONTACT_ID": str(contact_id)}}
        try:
            async with self._http.post(
                f"{config.ari_url}/channels/{channel_id}", params=params, json=body,
                auth=aiohttp.BasicAuth(config.ari_user, config.ari_password),
            ) as resp:
                if resp.status == 200:
                    return True
                logger.error(f"Asterisk refused the call to {endpoint}: {resp.status} {await resp.text()}")
        except aiohttp.ClientError as e:
            logger.error(f"Cannot reach Asterisk ARI at {config.ari_url}: {e}")
        return False

    async def stop(self) -> None:
        for task in list(self._tasks):
            task.cancel()
