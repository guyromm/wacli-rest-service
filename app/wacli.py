"""Thin async wrapper around the wacli CLI.

Every wacli command is invoked with --json; output is the envelope
  {"success": bool, "data": <any>, "error": str|null}
We surface `data` on success and raise WacliError on failure or non-zero exit.
"""
from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from .config import settings


class WacliError(Exception):
    def __init__(self, message: str, *, exit_code: int | None = None, stderr: str = ""):
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code
        self.stderr = stderr


def _build_env() -> dict[str, str]:
    env = dict(os.environ)
    env.update(settings.store_env)
    return env


async def run(args: list[str], *, timeout: float | None = None,
              lock_wait: str | None = None) -> Any:
    """Run `wacli --json [--account X] <args>` and return the parsed `data`.

    `lock_wait` (e.g. "15s") makes write commands wait for the store lock
    instead of failing immediately when `sync --follow` holds it.
    """
    cmd = [settings.wacli_bin, "--json"]
    if settings.wacli_account:
        cmd += ["--account", settings.wacli_account]
    if lock_wait:
        cmd += ["--lock-wait", lock_wait]
    cmd += args

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=_build_env(),
        )
        out, err = await asyncio.wait_for(
            proc.communicate(), timeout=timeout or settings.wacli_timeout
        )
    except FileNotFoundError as e:
        raise WacliError(f"wacli binary not found at {settings.wacli_bin}") from e
    except asyncio.TimeoutError as e:
        raise WacliError("wacli command timed out", exit_code=None) from e

    stderr = err.decode("utf-8", "replace").strip()
    stdout = out.decode("utf-8", "replace").strip()

    # wacli always emits the JSON envelope on stdout, even on logical failure.
    payload: dict[str, Any] | None = None
    if stdout:
        try:
            payload = json.loads(stdout)
        except json.JSONDecodeError:
            payload = None

    if payload is None:
        raise WacliError(
            f"wacli produced no/invalid JSON (exit {proc.returncode})",
            exit_code=proc.returncode,
            stderr=stderr or stdout,
        )

    if not payload.get("success", False):
        raise WacliError(
            payload.get("error") or "wacli command failed",
            exit_code=proc.returncode,
            stderr=stderr,
        )

    return payload.get("data")


# --- Convenience helpers (each returns wacli's `data`) -----------------------

async def doctor() -> Any:
    return await run(["doctor"])


async def send_text(to: str, message: str, *, reply_to: str | None = None,
                    mentions: list[str] | None = None, no_preview: bool = False) -> Any:
    args = ["send", "text", "--to", to, "--message", message]
    if reply_to:
        args += ["--reply-to", reply_to]
    for m in mentions or []:
        args += ["--mention", m]
    if no_preview:
        args += ["--no-preview"]
    return await run(args, lock_wait="15s")


async def send_file(to: str, path: str, *, caption: str | None = None,
                    filename: str | None = None, mime: str | None = None) -> Any:
    args = ["send", "file", "--to", to, "--file", path]
    if caption:
        args += ["--caption", caption]
    if filename:
        args += ["--filename", filename]
    if mime:
        args += ["--mime", mime]
    return await run(args, lock_wait="15s")


async def messages_list(*, chat: str | None = None, limit: int = 50,
                        from_me: bool | None = None, before: str | None = None,
                        after: str | None = None) -> Any:
    args = ["messages", "list", "--limit", str(limit)]
    if chat:
        args += ["--chat", chat]
    if from_me is True:
        args += ["--from-me"]
    elif from_me is False:
        args += ["--from-them"]
    if before:
        args += ["--before", before]
    if after:
        args += ["--after", after]
    return await run(args)


async def messages_search(query: str, *, chat: str | None = None, sender: str | None = None,
                          limit: int = 50, before: str | None = None, after: str | None = None,
                          msg_type: str | None = None) -> Any:
    args = ["messages", "search", query, "--limit", str(limit)]
    if chat:
        args += ["--chat", chat]
    if sender:
        args += ["--from", sender]
    if before:
        args += ["--before", before]
    if after:
        args += ["--after", after]
    if msg_type:
        args += ["--type", msg_type]
    return await run(args)


async def contacts_search(query: str) -> Any:
    return await run(["contacts", "search", query])


async def chats_list(*, query: str | None = None, limit: int = 50) -> Any:
    args = ["chats", "list", "--limit", str(limit)]
    if query:
        args += ["--query", query]
    return await run(args)


async def groups_list(*, query: str | None = None, limit: int = 50) -> Any:
    args = ["groups", "list", "--limit", str(limit)]
    if query:
        args += ["--query", query]
    return await run(args)


async def media_download(chat: str, msg_id: str, output_dir: str) -> Any:
    return await run(["media", "download", "--chat", chat, "--id", msg_id, "--output", output_dir],
                     lock_wait="15s")


async def messages_show(chat: str, msg_id: str) -> Any:
    """Read-only lookup of a single message (incl. media metadata + LocalPath)."""
    return await run(["messages", "show", "--id", msg_id, "--chat", chat])


async def messages_export(*, chat: str | None = None, limit: int = 1000,
                          before: str | None = None, after: str | None = None) -> Any:
    args = ["messages", "export", "--limit", str(limit)]
    if chat:
        args += ["--chat", chat]
    if before:
        args += ["--before", before]
    if after:
        args += ["--after", after]
    return await run(args)
