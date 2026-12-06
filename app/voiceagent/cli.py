"""Admin commands. The dashboard does all of this too; these are for scripts and first setup.
Run inside the app container:

  docker compose exec app python -m voiceagent.cli <command> ...

A business is picked by one of its phone numbers (--business 100).

  admin create you@example.com                platform admin login (prints the password once)
  user add owner@shop.com --business 100      business owner login (prints the password once)
  user reset owner@shop.com                   new password (prints it once)
  number add +919876543210 --business 100     calls to this number reach business 100's AI
  number list --business 100
  call 1001 --business 100                    one test call now (1001 = your softphone)
  campaign create --business 100 --name "Service reminder" --goal "..." --opening "..." --csv - < people.csv
  campaign list   --business 100
  campaign start  <campaign-id> --business 100
  campaign pause  <campaign-id> --business 100
  campaign status <campaign-id> --business 100

CSV columns: phone,name,details   (header row required; name and details are optional)
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from uuid import UUID

import asyncpg

from . import auth, phone
from .campaigns import create_campaign, parse_contacts
from .config import config
from .db import Database

TEST_GOAL = ("This is a test call. Ask how the customer is, tell them this is a test of the "
             "AI calling system, and ask if they want to book anything.")
TEST_OPENING = "வணக்கம் {name}! இது ஒரு test call. நீங்க நல்லா இருக்கீங்களா?"


def fail(msg: str) -> None:
    print(f"Error: {msg}", file=sys.stderr)
    sys.exit(1)


async def business_of(db: Database, number: str):
    route = await db.resolve_number(phone.normalize(number))
    if route is None:
        fail(f"no business has the number {number!r}")
    return route["business_id"], route["agent_id"]


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="voiceagent.cli", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    adm = sub.add_parser("admin").add_subparsers(dest="action", required=True)
    adm.add_parser("create").add_argument("email")

    usr = sub.add_parser("user").add_subparsers(dest="action", required=True)
    ua = usr.add_parser("add")
    ua.add_argument("email")
    ua.add_argument("--business", required=True)
    usr.add_parser("reset").add_argument("email")

    num = sub.add_parser("number").add_subparsers(dest="action", required=True)
    na = num.add_parser("add")
    na.add_argument("number")
    na.add_argument("--business", required=True)
    nl = num.add_parser("list")
    nl.add_argument("--business", required=True)

    c = sub.add_parser("call", help="one test call now")
    c.add_argument("phone")
    c.add_argument("--business", required=True)
    c.add_argument("--name", default="")
    c.add_argument("--goal", default=TEST_GOAL)
    c.add_argument("--opening", default=TEST_OPENING)

    camp = sub.add_parser("campaign").add_subparsers(dest="action", required=True)
    cc = camp.add_parser("create")
    cc.add_argument("--business", required=True)
    cc.add_argument("--name", required=True)
    cc.add_argument("--goal", required=True, help="what the AI should achieve, in English")
    cc.add_argument("--opening", required=True, help="first sentence, in Tamil; {name} = person's name")
    cc.add_argument("--csv", required=True, help="file with phone,name,details columns, or - for stdin")
    cc.add_argument("--parallel", type=int, default=1, help="calls at the same time (default 1)")
    cc.add_argument("--hours", default="10:00-19:00", help="calling hours, local time (default 10:00-19:00)")
    cc.add_argument("--attempts", type=int, default=2, help="tries per person (default 2)")
    cc.add_argument("--retry", type=int, default=120, help="minutes between tries (default 120)")
    for action in ("start", "pause", "status"):
        a = camp.add_parser(action)
        a.add_argument("campaign_id", type=UUID)
        a.add_argument("--business", required=True)
    cl = camp.add_parser("list")
    cl.add_argument("--business", required=True)
    return p


async def run(args, db: Database) -> None:
    if args.cmd == "admin" or (args.cmd == "user" and args.action == "reset"):
        if args.cmd == "admin":
            password = auth.new_password()
            try:
                await auth.create_user(db, None, args.email, password)
            except asyncpg.UniqueViolationError:
                fail(f"{args.email} already has a login (use: user reset {args.email})")
        else:
            async with db.pool.acquire() as conn:
                row = await conn.fetchrow("SELECT * FROM auth_user_by_email($1)", args.email)
            if row is None:
                fail(f"no login for {args.email}")
            password = auth.new_password()
            await auth.set_password(db, row["user_id"], password)
        print(f"Login: {args.email.lower()}   password: {password}   (shown only once)")
        return

    business_id, agent_id = await business_of(db, args.business)

    if args.cmd == "user":
        password = auth.new_password()
        try:
            await auth.create_user(db, business_id, args.email, password)
        except asyncpg.UniqueViolationError:
            fail(f"{args.email} already has a login")
        print(f"Login: {args.email.lower()}   password: {password}   (shown only once)")

    elif args.cmd == "number" and args.action == "add":
        number = phone.normalize(args.number)
        if phone.is_staff_extension(number):
            fail("1000-1099 are staff phones, not business numbers")
        if await db.resolve_number(number):
            fail(f"{number} is already used")
        async with db.tenant(business_id) as conn:
            await conn.execute("INSERT INTO phone_numbers (number, business_id, agent_id) VALUES ($1, $2, $3)",
                               number, business_id, agent_id)
        print(f"Calls to {number} now reach business {args.business}'s AI.")

    elif args.cmd == "number":
        async with db.tenant(business_id) as conn:
            for r in await conn.fetch("SELECT number FROM phone_numbers ORDER BY number"):
                print(r["number"])

    elif args.cmd == "call":
        number = phone.normalize(args.phone)
        cid = await create_campaign(db, business_id, agent_id, f"Test call to {number}",
                                    args.goal, args.opening,
                                    [{"phone": number, "name": args.name or None, "details": None}],
                                    hours="00:00-24:00", attempts=1, status="running")
        print(f"Calling {number} within a few seconds (campaign {cid}).")

    elif args.action == "create":
        text = sys.stdin.read() if args.csv == "-" else open(args.csv, encoding="utf-8-sig").read()
        contacts, problems = parse_contacts(text)
        for problem in problems:
            print(f"  skipped {problem}")
        if not contacts:
            fail("no valid phone numbers in the CSV")
        cid = await create_campaign(db, business_id, agent_id, args.name, args.goal, args.opening,
                                    contacts, parallel=args.parallel, hours=args.hours,
                                    attempts=args.attempts, retry=args.retry)
        print(f"Campaign {cid} created with {len(contacts)} people (paused).")
        print(f"Start it: python -m voiceagent.cli campaign start {cid} --business {args.business}")

    elif args.action in ("start", "pause"):
        async with db.tenant(business_id) as conn:
            done = await conn.fetchval(
                "UPDATE campaigns SET status = $2 WHERE id = $1 RETURNING id",
                args.campaign_id, "running" if args.action == "start" else "paused")
        if not done:
            fail("campaign not found for this business")
        print("Campaign started." if args.action == "start" else "Campaign paused.")

    elif args.action == "list":
        async with db.tenant(business_id) as conn:
            for r in await conn.fetch(
                    """SELECT c.id, c.name, c.status, count(cc.id) AS people
                       FROM campaigns c LEFT JOIN campaign_contacts cc ON cc.campaign_id = c.id
                       GROUP BY c.id ORDER BY c.created_at DESC"""):
                print(f"{r['id']}  {r['status']:<8}  {r['people']:>4} people  {r['name']}")

    elif args.action == "status":
        async with db.tenant(business_id) as conn:
            camp_row = await conn.fetchrow("SELECT name, status FROM campaigns WHERE id = $1",
                                           args.campaign_id)
            if camp_row is None:
                fail("campaign not found for this business")
            rows = await conn.fetch(
                """SELECT phone, name, status, attempts, result FROM campaign_contacts
                   WHERE campaign_id = $1 ORDER BY updated_at""", args.campaign_id)
        print(f"{camp_row['name']}: {camp_row['status']}")
        for r in rows:
            print(f"  {r['phone']:<15} {r['name'] or '':<15} {r['status']:<11} "
                  f"tries={r['attempts']}  {r['result'] or ''}")


async def main(argv: list[str]) -> None:
    args = parser().parse_args(argv)
    db = Database(config.database_url)
    await db.connect()
    try:
        await run(args, db)
    finally:
        await db.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
