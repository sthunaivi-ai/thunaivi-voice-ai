"""Dashboard logins: password hashing (scrypt, Python standard library) and sessions.

The session cookie holds a random token; the database stores only its sha256, so a database
leak does not give working sessions. Each session also has a CSRF token for forms.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from uuid import UUID

from .db import Database

SESSION_HOURS = 24 * 7
MIN_PASSWORD = 10
_N, _R, _P = 2 ** 14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r),
                             p=int(p), dklen=32)
        return hmac.compare_digest(got, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


_DUMMY_HASH = hash_password(secrets.token_hex(8))


def new_password() -> str:
    """Readable random password for new accounts (shown once)."""
    return "-".join(secrets.token_urlsafe(4).replace("_", "x").replace("-", "y") for _ in range(3))


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class Session:
    token: str
    user_id: UUID
    email: str
    role: str                    # 'owner' or 'admin'
    business_id: UUID | None     # business being worked on (None = admin overview)
    csrf: str
    phone: str | None = None     # this person's own phone, rung by the Call button

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


async def login(db: Database, email: str, password: str) -> str | None:
    """Returns a new session token, or None if the email/password is wrong."""
    async with db.pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM auth_user_by_email($1)", email.strip())
        if row is None:
            verify_password(password, _DUMMY_HASH)          # same time as a real check
            return None
        if not verify_password(password, row["password_hash"]):
            return None
        token = secrets.token_urlsafe(32)
        await conn.execute("SELECT auth_start_session($1, $2, $3, $4)", row["user_id"],
                           _token_hash(token), secrets.token_urlsafe(24), SESSION_HOURS)
        return token


async def get_session(db: Database, token: str | None) -> Session | None:
    if not token:
        return None
    async with db.pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM auth_session($1)", _token_hash(token))
    if row is None:
        return None
    return Session(token, row["user_id"], row["email"], row["role"], row["business_id"], row["csrf"],
                   row["phone"])


async def logout(db: Database, token: str) -> None:
    async with db.pool.acquire() as conn:
        await conn.execute("SELECT auth_end_session($1)", _token_hash(token))


async def set_password(db: Database, user_id: UUID, password: str) -> None:
    async with db.pool.acquire() as conn:
        await conn.execute("SELECT auth_set_password($1, $2)", user_id, hash_password(password))


async def set_phone(db: Database, user_id: UUID, phone: str) -> None:
    """'' = no own phone (the Call button rings the business's staff number)."""
    async with db.pool.acquire() as conn:
        await conn.execute("SELECT auth_set_phone($1, $2)", user_id, phone)


async def check_password(db: Database, email: str, password: str) -> bool:
    async with db.pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM auth_user_by_email($1)", email)
    return row is not None and verify_password(password, row["password_hash"])


async def create_user(db: Database, business_id: UUID | None, email: str, password: str) -> UUID:
    role = "owner" if business_id else "admin"
    async with db.pool.acquire() as conn:
        return await conn.fetchval("SELECT auth_create_user($1, $2, $3, $4)", business_id,
                                   email.strip().lower(), hash_password(password), role)


async def act_as(db: Database, token: str, business_id: UUID | None) -> None:
    async with db.pool.acquire() as conn:
        await conn.execute("SELECT auth_act_as($1, $2)", _token_hash(token), business_id)


class LoginLimiter:
    """At most 5 failed logins per email+IP, and 30 per IP, in 15 minutes."""

    WINDOW = 15 * 60

    def __init__(self):
        self._fails: dict[str, list[float]] = {}

    def _recent(self, key: str) -> list[float]:
        now = time.monotonic()
        recent = [t for t in self._fails.get(key, []) if now - t < self.WINDOW]
        if recent:
            self._fails[key] = recent
        else:
            self._fails.pop(key, None)
        return recent

    def blocked(self, ip: str, email: str) -> bool:
        return len(self._recent(f"{ip}|{email.lower()}")) >= 5 or len(self._recent(ip)) >= 30

    def failed(self, ip: str, email: str) -> None:
        now = time.monotonic()
        for key in (f"{ip}|{email.lower()}", ip):
            self._fails.setdefault(key, []).append(now)
