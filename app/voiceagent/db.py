"""Database access. Every tenant query runs inside `tenant()`, which sets the business id
for Row-Level Security, so one business can never read or write another's rows."""
from __future__ import annotations

import datetime as dt
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID
from zoneinfo import ZoneInfo

import asyncpg

from .config import config


class Database:
    def __init__(self, url: str):
        self._url = url
        self.pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        self.pool = await asyncpg.create_pool(self._url, min_size=1, max_size=10)

    async def close(self) -> None:
        if self.pool:
            await self.pool.close()

    @asynccontextmanager
    async def tenant(self, business_id: UUID) -> AsyncIterator[asyncpg.Connection]:
        assert self.pool is not None
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SELECT set_config('app.business_id', $1, true)", str(business_id))
                yield conn

    async def resolve_number(self, number: str) -> asyncpg.Record | None:
        """Which business/agent owns this number (the only cross-tenant lookup)."""
        assert self.pool is not None
        async with self.pool.acquire() as conn:
            return await conn.fetchrow("SELECT * FROM resolve_number($1)", number)

    async def load_agent(self, business_id: UUID, agent_id: UUID) -> dict | None:
        async with self.tenant(business_id) as conn:
            row = await conn.fetchrow(
                """SELECT a.*, b.name AS business_name, f.data AS flow,
                          (SELECT count(*) FROM resources r WHERE r.active) AS resource_count
                   FROM agents a JOIN businesses b ON b.id = a.business_id
                        LEFT JOIN flows f ON f.id = a.flow_id
                   WHERE a.id = $1""",
                agent_id,
            )
            return dict(row) if row else None

    async def start_call(self, business_id: UUID, agent_id: UUID, number: str,
                         caller: str, asterisk_id: str, direction: str = "inbound") -> UUID:
        async with self.tenant(business_id) as conn:
            return await conn.fetchval(
                """INSERT INTO calls (business_id, agent_id, number, caller, asterisk_id, direction)
                   VALUES ($1, $2, $3, $4, $5, $6) RETURNING id""",
                business_id, agent_id, number, caller, asterisk_id, direction,
            )

    async def manual_call_done(self, business_id: UUID, call_key: str, outcome: str) -> bool:
        """A call made with the dashboard's Call button ended (first report wins)."""
        async with self.tenant(business_id) as conn:
            done = await conn.fetchval(
                """UPDATE calls SET outcome = $2, ended_at = now()
                   WHERE asterisk_id = $1 AND direction = 'manual' AND outcome IS NULL RETURNING id""",
                call_key, outcome)
            return done is not None

    # ---- outbound campaigns -------------------------------------------------------------

    async def claim_due_contact(self, local_time: dt.time, local_date: dt.date) -> asyncpg.Record | None:
        assert self.pool is not None
        async with self.pool.acquire() as conn:
            return await conn.fetchrow("SELECT * FROM claim_due_contact($1, $2)", local_time, local_date)

    async def close_stale_calls(self, ai_minutes: int) -> int:
        """Close calls whose end was never reported (see close_stale_calls in the schema)."""
        assert self.pool is not None
        async with self.pool.acquire() as conn:
            return await conn.fetchval("SELECT close_stale_calls($1)", ai_minutes)

    async def closed_note(self, business_id: UUID, day: dt.date) -> str | None:
        """None = open that day; otherwise the holiday's note ('' if none was written)."""
        async with self.tenant(business_id) as conn:
            return await conn.fetchval("SELECT note FROM closed_days WHERE day = $1", day)

    async def start_staff_call(self, staff: str, customer: str, call_key: str,
                               business_number: str) -> UUID | None:
        """A staff phone dialled 0 + a number: save it as "Your call" for its business.
        Returns the business id, or None if the phone does not belong to exactly one business."""
        assert self.pool is not None
        async with self.pool.acquire() as conn:
            business_id = await conn.fetchval("SELECT staff_business($1)", staff)
        if business_id is None:
            return None
        async with self.tenant(business_id) as conn:
            await conn.execute(
                """INSERT INTO calls (business_id, agent_id, number, caller, asterisk_id, direction)
                   SELECT $1, (SELECT id FROM agents ORDER BY created_at LIMIT 1), $2, $3, $4, 'manual'""",
                business_id, business_number or None, customer, call_key)
        return business_id

    async def load_contact(self, business_id: UUID, contact_id: UUID) -> dict | None:
        """The contact plus its campaign, for an answered outbound call."""
        async with self.tenant(business_id) as conn:
            row = await conn.fetchrow(
                """SELECT cc.id, cc.phone, cc.name, cc.details, cc.amount, cc.due_date, cc.promise_date,
                          cc.pay_status, cp.agent_id, cp.goal, cp.opening, cp.kind, cp.pay_how,
                          cp.flow_id, f.data AS flow
                   FROM campaign_contacts cc JOIN campaigns cp ON cp.id = cc.campaign_id
                        LEFT JOIN flows f ON f.id = cp.flow_id
                   WHERE cc.id = $1""",
                contact_id,
            )
            return dict(row) if row else None

    @staticmethod
    async def _next_payment_stage(conn: asyncpg.Connection, contact_id: UUID) -> bool:
        """Payment reminders: move a contact to its next reminder day, if one is left.
        Returns True if it was rescheduled."""
        from .campaigns import call_time, next_call_day   # campaigns imports this module
        row = await conn.fetchrow(
            """SELECT cc.stage, cc.due_date, cp.kind, cp.pay_days, cp.window_start
               FROM campaign_contacts cc JOIN campaigns cp ON cp.id = cc.campaign_id
               WHERE cc.id = $1""", contact_id)
        if row is None or row["kind"] != "payment" or row["due_date"] is None:
            return False
        tz = ZoneInfo(config.timezone)
        today = dt.datetime.now(tz).date()
        found = next_call_day(row["due_date"], list(row["pay_days"]), row["stage"] + 1, today)
        if found is None:
            return False
        stage, day = found
        await conn.execute(
            """UPDATE campaign_contacts SET status = 'pending', stage = $2, attempts = 0,
                      next_attempt_at = $3, updated_at = now() WHERE id = $1""",
            contact_id, stage, call_time(day, row["window_start"], tz))
        return True

    async def contact_payment_answer(self, business_id: UUID, contact_id: UUID, answer: str,
                                     promise_date: dt.date | None, note: str, do_not_call: bool) -> None:
        async with self.tenant(business_id) as conn:
            await conn.execute(
                """UPDATE campaign_contacts SET pay_status = $2, promise_date = COALESCE($3, promise_date),
                          result = $4, updated_at = now(),
                          status = CASE WHEN $5 THEN 'do_not_call' ELSE status END
                   WHERE id = $1""",
                contact_id, answer, promise_date, note, do_not_call,
            )
            if do_not_call:
                await self._remember_do_not_call(conn, contact_id)

    @staticmethod
    async def _remember_do_not_call(conn: asyncpg.Connection, contact_id: UUID) -> None:
        """The person asked not to be called again: no campaign of this business calls them."""
        await conn.execute(
            """INSERT INTO do_not_call (business_id, phone, reason)
               SELECT business_id, phone, 'Asked on a call' FROM campaign_contacts WHERE id = $1
               ON CONFLICT DO NOTHING""", contact_id)

    async def contact_answered(self, business_id: UUID, contact_id: UUID, call_id: UUID) -> None:
        async with self.tenant(business_id) as conn:
            await conn.execute(
                """UPDATE campaign_contacts SET status = 'answered', call_id = $2, updated_at = now()
                   WHERE id = $1 AND status <> 'do_not_call'""",
                contact_id, call_id,
            )

    async def contact_result(self, business_id: UUID, contact_id: UUID, result: str,
                             do_not_call: bool) -> None:
        async with self.tenant(business_id) as conn:
            await conn.execute(
                """UPDATE campaign_contacts SET result = $2, updated_at = now(),
                          status = CASE WHEN $3 THEN 'do_not_call' ELSE status END
                   WHERE id = $1""",
                contact_id, result, do_not_call,
            )
            if do_not_call:
                await self._remember_do_not_call(conn, contact_id)

    async def contact_flow_result(self, business_id: UUID, contact_id: UUID, summary: str) -> None:
        """Save what the person chose in a call flow (e.g. "Appointment: Confirm") as the result,
        in front of anything the AI already wrote."""
        async with self.tenant(business_id) as conn:
            await conn.execute(
                """UPDATE campaign_contacts SET updated_at = now(),
                          result = CASE WHEN result IS NULL OR result = '' THEN $2
                                        ELSE $2 || ' · ' || result END
                   WHERE id = $1""",
                contact_id, summary[:500],
            )

    async def contact_finished(self, business_id: UUID, contact_id: UUID) -> None:
        """The call ended. Payment reminders that were not settled (nobody gave an answer, or the
        right person was not available) wait for the next reminder day; everything else is done."""
        async with self.tenant(business_id) as conn:
            row = await conn.fetchrow(
                "SELECT status, pay_status FROM campaign_contacts WHERE id = $1 FOR UPDATE", contact_id)
            if row is None or row["status"] != "answered":
                return
            if row["pay_status"] in (None, "not_available") and await self._next_payment_stage(conn, contact_id):
                return
            await conn.execute(
                "UPDATE campaign_contacts SET status = 'done', updated_at = now() WHERE id = $1", contact_id)

    async def contact_not_reached(self, business_id: UUID, contact_id: UUID,
                                  failed: bool = False, retry_in_minutes: int | None = None) -> str | None:
        """Nobody answered (or the call could not be placed): retry later, or give up after
        the campaign's max attempts. Does nothing if the call was answered meanwhile."""
        async with self.tenant(business_id) as conn:
            status = await conn.fetchval(
                """UPDATE campaign_contacts cc SET
                          status = CASE WHEN $3::int IS NOT NULL OR cc.attempts < cp.max_attempts
                                        THEN 'pending'
                                        WHEN $2 THEN 'failed' ELSE 'no_answer' END,
                          attempts = CASE WHEN $3::int IS NOT NULL THEN cc.attempts - 1 ELSE cc.attempts END,
                          next_attempt_at = now() + make_interval(mins => COALESCE($3::int, cp.retry_minutes)),
                          updated_at = now()
                   FROM campaigns cp
                   WHERE cc.id = $1 AND cp.id = cc.campaign_id AND cc.status = 'calling'
                   RETURNING cc.status""",
                contact_id, failed, retry_in_minutes,
            )
            # Payment reminders: out of tries today, so try again on the next reminder day.
            if status in ("no_answer", "failed") and await self._next_payment_stage(conn, contact_id):
                return "pending"
            return status

    async def save_message(self, business_id: UUID, call_id: UUID, message: dict) -> None:
        async with self.tenant(business_id) as conn:
            await conn.execute(
                "UPDATE calls SET message = $2::jsonb, outcome = 'message_taken' WHERE id = $1",
                call_id, json.dumps(message, ensure_ascii=False),
            )

    async def finish_call(self, business_id: UUID, call_id: UUID, transcript: list,
                          outcome: str, answers: list | None = None) -> None:
        async with self.tenant(business_id) as conn:
            await conn.execute(
                """UPDATE calls SET ended_at = now(), transcript = $2::jsonb,
                          outcome = COALESCE(outcome, $3), answers = $4::jsonb
                   WHERE id = $1""",
                call_id, json.dumps(transcript, ensure_ascii=False), outcome,
                json.dumps(answers, ensure_ascii=False) if answers else None,
            )
