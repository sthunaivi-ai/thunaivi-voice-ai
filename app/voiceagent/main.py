"""FastAPI app. Asterisk opens one WebSocket to /ws per call (see asterisk/websocket_client.conf)."""
from __future__ import annotations

import asyncio
import sys
from contextlib import asynccontextmanager
from uuid import UUID

import aiohttp
from fastapi import FastAPI, WebSocket
from fastapi.responses import PlainTextResponse
from loguru import logger

from . import manualcall, phone
from .bot import _active_calls as active_calls
from .bot import run_call
from .callcontrol import pop_next_action
from .config import config
from .db import Database
from .dialer import Dialer
from .services import preload_whisper

logger.remove()
logger.add(sys.stderr, level=config.log_level)

db = Database(config.database_url)
HOUSEKEEPING_SECONDS = 300


async def housekeeping() -> None:
    """Every few minutes: close calls whose end was never reported (app restart, Asterisk crash),
    so they do not stay "In progress" forever."""
    while True:
        try:
            closed = await db.close_stale_calls(config.max_call_seconds // 60 + 5)
            if closed:
                logger.warning(f"Closed {closed} call(s) whose end was never reported")
        except Exception:  # noqa: BLE001 - try again next round
            logger.exception("Housekeeping failed")
        await asyncio.sleep(HOUSEKEEPING_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.connect()
    app.state.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
    logger.info(f"Loading Whisper '{config.whisper_model}' (first start downloads it)...")
    await asyncio.to_thread(preload_whisper, config.whisper_model)
    dialer, dialer_task = None, None
    if config.ari_password:
        dialer = Dialer(db, app.state.http, active_calls)
        dialer_task = asyncio.create_task(dialer.run())
    else:
        logger.warning("ARI_PASSWORD not set: outbound calls are off (run setup.sh)")
    housekeeping_task = asyncio.create_task(housekeeping())
    logger.info("Ready for calls")
    yield
    housekeeping_task.cancel()
    if dialer_task:
        dialer_task.cancel()
        await dialer.stop()
    await app.state.http.close()
    await db.close()


app = FastAPI(title="thunaivi", lifespan=lifespan)


@app.get("/health")
async def health():
    return {"ok": True}


@app.get("/calls/{asterisk_id}/next", response_class=PlainTextResponse)
async def next_action(asterisk_id: str):
    """Asked by Asterisk once the AI's side of a call ends: "hangup" or "transfer:<number>".
    Only reachable from the server itself (the app port is bound to 127.0.0.1)."""
    return pop_next_action(asterisk_id)


@app.get("/manual/{business_id}/{call_key}/done", response_class=PlainTextResponse)
async def manual_call_done(business_id: UUID, call_key: str, status: str = ""):
    """Asterisk: a call started with the dashboard's Call button ended (see manualcall.py).
    Only reachable from the server itself; RLS keeps the update inside that business."""
    saved = await db.manual_call_done(business_id, call_key[:64], manualcall.outcome(status))
    logger.info(f"Click-to-call {call_key} ended: {status} ({'saved' if saved else 'unknown call'})")
    return "ok"


@app.get("/staff-call/start", response_class=PlainTextResponse)
async def staff_call_start(ext: str = "", number: str = "", key: str = ""):
    """Asterisk: a staff softphone dialled 0 + a 10-digit number ([from-softphone]). Saves it in
    Calls as "You called" for that staff member's business and returns the business id, so the
    end of the call can be reported to /manual/.../done. "" = not saved (the call still goes out)."""
    staff = phone.normalize(ext)
    if not (key and number.isdigit() and len(number) == 10 and number[0] in "123456789"
            and phone.is_staff_extension(staff)):
        return ""
    business_id = await db.start_staff_call(staff, "+91" + number, key[:64],
                                            phone.normalize(config.outbound_caller_id or ""))
    logger.info(f"Staff {staff} is calling {number}: {'saved' if business_id else 'no single business'}")
    return str(business_id) if business_id else ""


@app.websocket("/ws")
async def asterisk_call(websocket: WebSocket):
    # Asterisk asks for the "media" subprotocol; echo it back when requested.
    requested = websocket.scope.get("subprotocols") or []
    await websocket.accept(subprotocol="media" if "media" in requested else None)
    try:
        await run_call(websocket, db, app.state.http)
    except Exception:  # noqa: BLE001 - one failed call must not take down the server
        logger.exception("Call failed")
