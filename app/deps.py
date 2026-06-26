"""Authentication & authorization dependencies."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import db
from .security import hash_token

_bearer = HTTPBearer(auto_error=False)


@dataclass
class Client:
    id: str
    name: str
    scopes: list[str]
    # Optional capability limits, e.g. {"chat": "...@s.whatsapp.net", "after": "2026-04-24"}
    constraints: dict = field(default_factory=dict)


class AuthError(Exception):
    def __init__(self, status: int, detail: str):
        self.status = status
        self.detail = detail


def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


async def current_client(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Client:
    if creds is None or not creds.credentials:
        raise AuthError(401, "missing bearer token")

    row = await db.fetchrow(
        "SELECT id, name, scopes, revoked_at, expires_at, constraints "
        "FROM api_clients WHERE token_hash = ?",
        (hash_token(creds.credentials),),
    )
    if row is None:
        raise AuthError(401, "invalid token")
    if row["revoked_at"] is not None:
        raise AuthError(401, "token revoked")
    exp = _parse_dt(row["expires_at"])
    if exp is not None and datetime.now(timezone.utc) >= exp:
        raise AuthError(401, "token expired")

    scopes = [s for s in (row["scopes"] or "").split(",") if s]
    try:
        constraints = json.loads(row["constraints"] or "{}")
    except (ValueError, TypeError):
        constraints = {}

    client = Client(id=str(row["id"]), name=row["name"], scopes=scopes, constraints=constraints)
    request.state.client_id = client.id
    request.state.client_name = client.name
    await db.execute("UPDATE api_clients SET last_used_at = datetime('now') WHERE id = ?", (client.id,))
    return client


def require_scope(scope: str):
    async def _dep(client: Client = Depends(current_client)) -> Client:
        if "admin" in client.scopes or scope in client.scopes:
            return client
        raise AuthError(403, f"scope '{scope}' required")

    return _dep


# --- capability-constraint enforcement (used by the read endpoints) ---------- #

def enforce_message_scope(client: Client, chat: str | None, after: str | None) -> tuple[str | None, str | None]:
    """Apply a constrained key's chat/after limits; returns the effective (chat, after).

    - chat: if the key is pinned to a conversation, force it (and reject a mismatch).
    - after: floor — the caller may narrow to a later time, never widen earlier.
    """
    c = client.constraints or {}
    pinned = c.get("chat")
    allowed = c.get("chats")            # multi-chat permission list
    if pinned:
        if chat and chat != pinned:
            raise AuthError(403, "this token may only read its permitted conversation")
        chat = pinned
    elif allowed:
        if not chat:
            raise AuthError(400, f"specify ?chat=<one of the token's permitted conversations: {allowed}>")
        if chat not in allowed:
            raise AuthError(403, "this token may only read its permitted conversations")
    floor = c.get("after")
    if floor:
        rd, fd = _parse_dt(after), _parse_dt(floor)
        if after is None or (rd and fd and rd < fd):
            after = floor
    return chat, after


def forbid_if_scoped(client: Client) -> None:
    """Reject non-conversation endpoints for a chat-pinned (single or multi) key."""
    c = client.constraints or {}
    if c.get("chat") or c.get("chats"):
        raise AuthError(403, "this token is restricted to specific conversation(s)")
