"""Alerts to the business when the AI takes a message or makes a booking: an email (SMTP_* in
.env) and/or a webhook (an https URL the business gives, e.g. to connect WhatsApp, Slack or a
CRM through their own tools). Set per business in the dashboard (AI receptionist -> Alerts).

Alerts never slow down or break a call: they run in the background and failures are only logged.
Webhooks only go to public internet addresses, so a business cannot use them to reach this
server's own services (Asterisk, the database...).
"""
from __future__ import annotations

import asyncio
import errno
import ipaddress
import smtplib
import socket
import ssl
from email.message import EmailMessage
from urllib.parse import urlsplit
from uuid import UUID

import aiohttp
from aiohttp.abc import AbstractResolver
from aiohttp.resolver import DefaultResolver
from loguru import logger

from .config import config

_tasks: set[asyncio.Task] = set()


def _clean(value) -> str:
    """One line of text: no line breaks (they could add e-mail headers)."""
    return " ".join(str(value or "").split())


def _ip_allowed(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return False


class _PublicOnlyResolver(AbstractResolver):
    """Resolves like normal, but drops private, loopback and other non-internet addresses.
    Checked at connect time, so a name cannot be switched to 127.0.0.1 after a check."""

    def __init__(self):
        self._inner = DefaultResolver()

    async def resolve(self, host: str, port: int = 0, family: int = socket.AF_INET):
        found = [r for r in await self._inner.resolve(host, port, family) if _ip_allowed(r["host"])]
        if not found:
            raise OSError(errno.EACCES, f"{host} is not a public internet address")
        return found

    async def close(self) -> None:
        await self._inner.close()


async def post_json(url: str, payload: dict, *, allow_private: bool = False) -> str:
    """POST the alert. Returns "sent" or a short reason it failed."""
    try:
        # aiohttp does not ask the resolver about addresses written as numbers: check those here.
        host = urlsplit(url).hostname or ""
        if not allow_private and _looks_like_ip(host) and not _ip_allowed(host):
            return "refused: not a public internet address"
        connector = aiohttp.TCPConnector(resolver=None if allow_private else _PublicOnlyResolver())
        async with aiohttp.ClientSession(connector=connector, timeout=aiohttp.ClientTimeout(total=10)) as http:
            async with http.post(url, json=payload, allow_redirects=False) as resp:
                return "sent" if 200 <= resp.status < 300 else f"failed: the address answered {resp.status}"
    except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError) as e:
        return f"failed: {_clean(e)[:200] or type(e).__name__}"


def _looks_like_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _send_mail(to: str, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"] = config.smtp_from
    msg["To"] = to
    msg["Subject"] = _clean(subject)
    msg.set_content(body)
    security = config.smtp_security.lower()
    if security == "ssl":
        server = smtplib.SMTP_SSL(config.smtp_host, config.smtp_port, timeout=20,
                                  context=ssl.create_default_context())
    else:
        server = smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=20)
    with server:
        if security == "starttls":
            server.starttls(context=ssl.create_default_context())
        if config.smtp_user:
            server.login(config.smtp_user, config.smtp_password)
        server.send_message(msg)


async def send_email(to: str, subject: str, body: str) -> str:
    if not config.smtp_host:
        return "off: no mail server set (SMTP_HOST in .env)"
    try:
        await asyncio.to_thread(_send_mail, to, subject, body)
        return "sent"
    except (smtplib.SMTPException, OSError, ValueError) as e:
        return f"failed: {_clean(e)[:120] or type(e).__name__}"


def link(path: str) -> str:
    return f"https://{config.dashboard_domain}{path}" if config.dashboard_domain else path


async def alert(db, business_id: UUID, event: str, title: str, details: dict[str, str],
                path: str) -> dict[str, str]:
    """Send one alert to wherever this business wants them. Returns what happened per channel."""
    async with db.tenant(business_id) as conn:
        biz = await conn.fetchrow("SELECT name, notify_email, notify_webhook FROM businesses")
    if biz is None:
        return {}
    details = {k: _clean(v) for k, v in details.items() if v}
    result = {}
    if biz["notify_email"]:
        body = "\n".join([title, ""] + [f"{k}: {v}" for k, v in details.items()]
                         + ["", f"Open: {link(path)}", "", f"— thunaivi, for {biz['name']}"])
        result["email"] = await send_email(biz["notify_email"], f"{biz['name']}: {title}", body)
    if biz["notify_webhook"]:
        result["webhook"] = await post_json(biz["notify_webhook"], {
            "event": event, "business": biz["name"], "title": title, "details": details, "link": link(path)})
    for channel, outcome in result.items():
        (logger.info if outcome == "sent" else logger.warning)(f"Alert {event} by {channel}: {outcome}")
    return result


def fire(db, business_id: UUID, event: str, title: str, details: dict[str, str], path: str) -> None:
    """Send an alert in the background (never delays or breaks the call)."""
    async def run():
        try:
            await alert(db, business_id, event, title, details, path)
        except Exception:  # noqa: BLE001
            logger.exception("Alert failed")
    task = asyncio.create_task(run())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
