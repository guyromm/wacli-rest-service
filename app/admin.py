"""Command-line admin for the wacli REST service.

Usage (via the `wacli-admin` wrapper, or `python -m app.admin`):

    wacli-admin init-db
    wacli-admin keys create --name crm --scopes read,send [--note "..."]
        [--expires 2h] [--chat <jid>] [--after 2026-04-24]
    wacli-admin keys list
    wacli-admin keys revoke <id-or-name>
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sqlite3
import sys
import uuid
from datetime import datetime, timedelta, timezone

from . import db
from .config import settings
from .security import generate_token, parse_scopes


def _expires_at(spec: str | None) -> str | None:
    """Turn '2h'/'30m'/'7d'/'90s' into an ISO8601 UTC instant; pass ISO through; None = never."""
    if not spec:
        return None
    m = re.fullmatch(r"\s*(\d+)\s*([smhd])\s*", spec)
    if m:
        secs = int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]
        return (datetime.now(timezone.utc) + timedelta(seconds=secs)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return spec


async def cmd_init_db(_args) -> int:
    await db.init_schema()
    print("schema applied to", settings.service_db_path)
    return 0


async def cmd_keys_create(args) -> int:
    try:
        scopes = parse_scopes(args.scopes)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    constraints: dict = {}
    if args.chat:
        parts = [c.strip() for c in args.chat.split(",") if c.strip()]
        if len(parts) == 1:
            constraints["chat"] = parts[0]
        elif len(parts) > 1:
            constraints["chats"] = parts
    if args.after:
        constraints["after"] = args.after
    expires_at = _expires_at(args.expires)

    token, token_hash, prefix = generate_token()
    key_id = uuid.uuid4().hex
    try:
        await db.execute(
            """INSERT INTO api_clients
                 (id, name, token_prefix, token_hash, scopes, note, expires_at, constraints)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (key_id, args.name, prefix, token_hash, ",".join(scopes), args.note,
             expires_at, json.dumps(constraints)),
        )
    except sqlite3.IntegrityError as e:
        if "api_clients.name" in str(e):
            print(f"error: a client named '{args.name}' already exists", file=sys.stderr)
            return 1
        raise
    print("API key created. Store this token now — it will not be shown again:\n")
    print(f"  id:       {key_id}")
    print(f"  name:     {args.name}")
    print(f"  scopes:   {', '.join(scopes)}")
    print(f"  expires:  {expires_at or 'never'}")
    if constraints:
        print(f"  limits:   {json.dumps(constraints)}")
    print(f"\n  token:    {token}\n")
    print("Use it as:  Authorization: Bearer " + token)
    return 0


async def cmd_keys_list(_args) -> int:
    rows = await db.fetch(
        """SELECT id, name, token_prefix, scopes, created_at, last_used_at,
                  revoked_at, expires_at, constraints
             FROM api_clients ORDER BY created_at"""
    )
    if not rows:
        print("(no API keys yet)")
        return 0
    now = datetime.now(timezone.utc)
    for r in rows:
        scopes = ", ".join(s for s in (r["scopes"] or "").split(",") if s)
        if r["revoked_at"]:
            state = "REVOKED"
        elif r["expires_at"] and r["expires_at"] <= now.strftime("%Y-%m-%dT%H:%M:%SZ"):
            state = "EXPIRED"
        else:
            state = "active"
        extra = ""
        if r["expires_at"]:
            extra += f"  exp={r['expires_at']}"
        if r["constraints"] and r["constraints"] != "{}":
            extra += f"  limits={r['constraints']}"
        print(f"{r['name']:<20} {r['token_prefix']}…  [{scopes}]  {state}{extra}  id={r['id']}")
    return 0


async def cmd_keys_revoke(args) -> int:
    row = await db.fetchrow(
        "SELECT name FROM api_clients WHERE (id = ? OR name = ?) AND revoked_at IS NULL",
        (args.target, args.target),
    )
    if row is None:
        print("error: key not found or already revoked", file=sys.stderr)
        return 1
    await db.execute(
        "UPDATE api_clients SET revoked_at = datetime('now') WHERE id = ? OR name = ?",
        (args.target, args.target),
    )
    print(f"revoked: {row['name']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="wacli-admin", description="Admin for the wacli REST service")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init-db", help="apply schema.sql (idempotent)").set_defaults(fn=cmd_init_db)

    keys = sub.add_parser("keys", help="manage API keys")
    keys_sub = keys.add_subparsers(dest="keys_cmd", required=True)

    kc = keys_sub.add_parser("create", help="mint a new API key")
    kc.add_argument("--name", required=True)
    kc.add_argument("--scopes", default="read", help="comma list: read,send,admin")
    kc.add_argument("--note", default=None)
    kc.add_argument("--expires", default=None, help="TTL like 2h/30m/7d, or ISO8601 UTC; default: never")
    kc.add_argument("--chat", default=None,
                    help="restrict to this chat JID, or a comma-separated list of JIDs")
    kc.add_argument("--after", default=None, help="restrict to messages after this time (YYYY-MM-DD or RFC3339)")
    kc.set_defaults(fn=cmd_keys_create)

    keys_sub.add_parser("list", help="list API keys").set_defaults(fn=cmd_keys_list)

    kr = keys_sub.add_parser("revoke", help="revoke a key by id or name")
    kr.add_argument("target")
    kr.set_defaults(fn=cmd_keys_revoke)

    return p


async def _amain(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    await db.open_db()
    try:
        return await args.fn(args)
    finally:
        await db.close_db()


def main() -> None:
    sys.exit(asyncio.run(_amain(sys.argv[1:])))


if __name__ == "__main__":
    main()
