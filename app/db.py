"""SQLite access for the service's own data (API keys + audit log).

Uses the stdlib sqlite3 driver (WAL mode) wrapped with asyncio.to_thread so the
async request handlers don't block the event loop. Traffic is light (an auth
lookup + an audit insert per request), so a single shared connection guarded by
a lock is plenty.
"""
from __future__ import annotations

import asyncio
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .config import settings

_conn: sqlite3.Connection | None = None
_lock = threading.Lock()


def _connect() -> sqlite3.Connection:
    global _conn
    path = Path(settings.service_db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA synchronous=NORMAL")
    _conn = conn
    return conn


async def open_db() -> None:
    await asyncio.to_thread(_connect)
    await init_schema()


async def close_db() -> None:
    global _conn
    if _conn is not None:
        c, _conn = _conn, None
        await asyncio.to_thread(c.close)


def _require() -> sqlite3.Connection:
    if _conn is None:
        raise RuntimeError("SQLite connection not initialised")
    return _conn


def _do_fetchone(sql: str, params: tuple) -> dict[str, Any] | None:
    with _lock:
        row = _require().execute(sql, params).fetchone()
        return dict(row) if row is not None else None


def _do_fetchall(sql: str, params: tuple) -> list[dict[str, Any]]:
    with _lock:
        rows = _require().execute(sql, params).fetchall()
        return [dict(r) for r in rows]


def _do_execute(sql: str, params: tuple) -> int:
    with _lock:
        conn = _require()
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.rowcount


async def fetchrow(sql: str, params: tuple = ()) -> dict[str, Any] | None:
    return await asyncio.to_thread(_do_fetchone, sql, params)


async def fetch(sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    return await asyncio.to_thread(_do_fetchall, sql, params)


async def execute(sql: str, params: tuple = ()) -> int:
    """Run a write; returns affected row count."""
    return await asyncio.to_thread(_do_execute, sql, params)


async def init_schema() -> None:
    schema = (Path(__file__).resolve().parent.parent / "schema.sql").read_text()

    def _init() -> None:
        with _lock:
            conn = _require()
            conn.executescript(schema)
            conn.commit()

    await asyncio.to_thread(_init)
