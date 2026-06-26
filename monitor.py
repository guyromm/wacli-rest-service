#!/usr/bin/env python3
"""One-shot snapshot of the wacli store: per-type counts + latest timestamp.

Reads live from wacli (its SQLite store) — safe to run while sync holds the
write lock, since these are read commands. Designed to be run under `watch`
(see monitor.sh), but works standalone too.
"""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

# Display in Israel time (DST-aware) regardless of the host tz (Hetzner = Berlin).
TZ = ZoneInfo("Asia/Jerusalem")

WACLI = os.environ.get("WACLI_BIN", os.path.expanduser("~/.local/bin/wacli"))
STORE = os.environ.get("WACLI_STORE_DIR", os.path.expanduser("~/.local/state/wacli"))
ENV = {**os.environ, "WACLI_STORE_DIR": STORE}


def wj(args, timeout=30):
    """Run `wacli --json <args>` and return its `data`, or None on any failure."""
    try:
        p = subprocess.run([WACLI, "--json", *args], capture_output=True,
                           text=True, env=ENV, timeout=timeout)
        d = json.loads(p.stdout)
        return d.get("data") if d.get("success") else None
    except Exception:
        return None


def parse_ts(s):
    if not s or str(s).startswith("0001-01-01"):
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None


def fmt(dt):
    if not dt:
        return "—"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TZ).strftime("%Y-%m-%d %H:%M:%S")


def max_ts(items, key):
    best = None
    for it in items or []:
        if isinstance(it, dict):
            t = parse_ts(it.get(key))
            if t and (best is None or t > best):
                best = t
    return best


def _list(data, *keys):
    """Unwrap a wacli list payload (may be a bare list or {key: [...]})."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in keys:
            if isinstance(data.get(k), list):
                return data[k]
    return []


doc = wj(["doctor"]) or {}
store = doc.get("store", {}) if isinstance(doc, dict) else {}

msgs = _list(wj(["messages", "list", "--limit", "1"]), "messages")
latest_msg = parse_ts(msgs[0].get("Timestamp")) if msgs else None

latest_chat = max_ts(_list(wj(["chats", "list", "--limit", "100000"])), "last_message_ts")
latest_grp = max_ts(_list(wj(["groups", "list", "--limit", "100000"])), "UpdatedAt")

now = datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S %Z")
auth = doc.get("authenticated")
jid = doc.get("linked_jid", "") or ""
conn = doc.get("connected")
lock = doc.get("lock_held")

print(f"wacli store monitor — {now}")
print("=" * 52)
print(f"{'type':<10}{'count':>12}   latest")
print("-" * 52)
print(f"{'messages':<10}{store.get('messages', 0):>12,}   {fmt(latest_msg)}")
print(f"{'chats':<10}{store.get('chats', 0):>12,}   {fmt(latest_chat)}")
print(f"{'contacts':<10}{store.get('contacts', 0):>12,}   {'— (no timestamp)'}")
print(f"{'groups':<10}{store.get('groups', 0):>12,}   {fmt(latest_grp)}")
print("-" * 52)
print(f"last_sync : {fmt(parse_ts(doc.get('last_sync_at')))}")
print(f"auth      : {('linked ' + jid) if auth else 'NOT linked'}"
      f"  |  connected: {'yes' if conn else 'no'}  |  lock_held: {lock}")
