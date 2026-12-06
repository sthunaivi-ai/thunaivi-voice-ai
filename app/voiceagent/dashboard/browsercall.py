"""Test call in the browser: the dashboard stands in for Asterisk.

The browser sends microphone audio (16 kHz, 16-bit, 20 ms frames) and keypad presses over a
WebSocket; this module passes them to the call app's /ws exactly as Asterisk's chan_websocket
would, and passes the AI's voice back. So the test hears the same AI, tools and speed as a
real phone call; only the phone line is missing.
"""
from __future__ import annotations

import asyncio
import json
from urllib.parse import urlencode

import aiohttp
from fastapi import WebSocket

FRAME = 640                    # bytes in 20 ms of 16 kHz 16-bit audio
KEYS = set("0123456789*#")


def ws_url(app_url: str, query: dict) -> str:
    base = app_url.rstrip("/")
    if base.startswith("https://"):
        base = "wss://" + base[len("https://"):]
    elif base.startswith("http://"):
        base = "ws://" + base[len("http://"):]
    return f"{base}/ws?{urlencode(query)}"


def command(text: str) -> str:
    """The app's text messages are Asterisk commands, as {"command": "X"} or plain "X"."""
    try:
        data = json.loads(text)
    except ValueError:
        return text.split(" ", 1)[0].strip()
    return str(data.get("command", "")) if isinstance(data, dict) else ""


async def relay(browser: WebSocket, app_url: str, query: dict, max_seconds: int) -> str:
    """Run one test call. Returns how it ended: "ai" (the AI hung up), "caller" (the browser
    hung up or went away), "time" (time limit) or "noapp" (the call app did not answer)."""
    call_id = query["call_id"]
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, connect=10)) as http:
        try:
            app = await http.ws_connect(ws_url(app_url, query), protocols=("media",),
                                        max_msg_size=1 << 20, autoping=True)
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError):
            return "noapp"
        async with app:
            await app.send_str(json.dumps({
                "event": "MEDIA_START", "connection_id": call_id, "channel": f"WebSocket/{call_id}",
                "channel_id": call_id, "format": "slin16", "optimal_frame_size": FRAME, "ptime": 20}))
            await browser.send_json({"event": "connected"})

            async def up():
                """Browser -> app: microphone frames, keypad presses, hang up."""
                while True:
                    msg = await browser.receive()
                    if msg["type"] == "websocket.disconnect":
                        return
                    data = msg.get("bytes")
                    if data is not None:
                        if len(data) == FRAME:
                            await app.send_bytes(data)
                        continue
                    try:
                        cmd = json.loads(msg.get("text") or "")
                    except ValueError:
                        continue
                    if not isinstance(cmd, dict):
                        continue
                    key = cmd.get("key")
                    if isinstance(key, str) and key in KEYS:
                        await app.send_str(json.dumps({"event": "DTMF_END", "digit": key}))
                    elif cmd.get("hangup"):
                        return

            async def down():
                """App -> browser: the AI's voice; "stop talking" when the caller cuts in."""
                async for msg in app:
                    if msg.type == aiohttp.WSMsgType.BINARY:
                        await browser.send_bytes(msg.data)
                    elif msg.type == aiohttp.WSMsgType.TEXT:
                        cmd = command(msg.data)
                        if cmd == "FLUSH_MEDIA":
                            await browser.send_json({"event": "flush"})
                        elif cmd == "HANGUP":
                            return

            up_task, down_task = asyncio.create_task(up()), asyncio.create_task(down())
            done, pending = await asyncio.wait({up_task, down_task}, timeout=max_seconds,
                                               return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            await asyncio.gather(up_task, down_task, return_exceptions=True)
            if not done:
                return "time"
            # The AI ended the call only if the app side finished cleanly (a failed send to a
            # closed browser also ends down(), with an error).
            if down_task in done and not down_task.cancelled() and down_task.exception() is None:
                return "ai"
            return "caller"


async def next_step(app_url: str, call_id: str) -> str | None:
    """After the AI hangs up, Asterisk asks the app what to do. A transfer number, or None."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as http:
            async with http.get(f"{app_url.rstrip('/')}/calls/{call_id}/next") as r:
                answer = (await r.text()).strip() if r.status == 200 else ""
    except (aiohttp.ClientError, OSError, asyncio.TimeoutError):
        return None
    return answer[len("transfer:"):] if answer.startswith("transfer:") else None
