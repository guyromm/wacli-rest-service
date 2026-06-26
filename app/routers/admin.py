"""Admin endpoints: manage API keys and read the audit log. Requires 'admin' scope."""
from __future__ import annotations

import sqlite3
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import db
from ..deps import Client, require_scope
from ..security import generate_token, parse_scopes

router = APIRouter(prefix="/v1/admin", tags=["admin"])


class CreateKey(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    scopes: list[str] = Field(default_factory=lambda: ["read"])
    note: str | None = None


@router.post("/keys", status_code=201)
async def create_key(body: CreateKey, request: Request,
                     client: Client = Depends(require_scope("admin"))):
    """Mint a new API key. The plaintext token is returned ONCE — store it now."""
    try:
        scopes = parse_scopes(body.scopes)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    token, token_hash, prefix = generate_token()
    key_id = uuid.uuid4().hex
    try:
        await db.execute(
            """INSERT INTO api_clients (id, name, token_prefix, token_hash, scopes, note)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (key_id, body.name, prefix, token_hash, ",".join(scopes), body.note),
        )
    except sqlite3.IntegrityError as e:
        if "api_clients.name" in str(e):
            raise HTTPException(status_code=409, detail=f"client name '{body.name}' already exists")
        raise
    row = await db.fetchrow("SELECT created_at FROM api_clients WHERE id = ?", (key_id,))
    request.state.audit_action = "admin.keys.create"
    request.state.audit_target = body.name
    return {
        "id": key_id,
        "name": body.name,
        "scopes": scopes,
        "token": token,            # shown only once
        "token_prefix": prefix,
        "created_at": row["created_at"] if row else None,
    }


@router.get("/keys")
async def list_keys(request: Request, client: Client = Depends(require_scope("admin"))):
    request.state.audit_action = "admin.keys.list"
    rows = await db.fetch(
        """SELECT id, name, token_prefix, scopes, note, created_at, last_used_at, revoked_at
             FROM api_clients ORDER BY created_at"""
    )
    for r in rows:
        r["scopes"] = [s for s in (r["scopes"] or "").split(",") if s]
    return {"count": len(rows), "keys": rows}


@router.delete("/keys/{key_id}")
async def revoke_key(key_id: str, request: Request,
                     client: Client = Depends(require_scope("admin"))):
    row = await db.fetchrow(
        "SELECT name FROM api_clients WHERE id = ? AND revoked_at IS NULL", (key_id,)
    )
    if row is None:
        raise HTTPException(status_code=404, detail="key not found or already revoked")
    await db.execute("UPDATE api_clients SET revoked_at = datetime('now') WHERE id = ?", (key_id,))
    request.state.audit_action = "admin.keys.revoke"
    request.state.audit_target = row["name"]
    return {"revoked": True, "id": key_id, "name": row["name"]}


@router.get("/audit")
async def read_audit(request: Request,
                     limit: int = Query(100, ge=1, le=1000),
                     client: Client = Depends(require_scope("admin"))):
    request.state.audit_action = "admin.audit.read"
    rows = await db.fetch(
        """SELECT id, ts, client_name, method, path, action, target, status, duration_ms, remote_addr
             FROM audit_log ORDER BY ts DESC LIMIT ?""",
        (limit,),
    )
    return {"count": len(rows), "entries": rows}
