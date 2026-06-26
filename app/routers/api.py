"""Core v1 endpoints: status, sending, and reading messages/contacts/chats/groups."""
from __future__ import annotations

import asyncio
import os
import tempfile
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import wacli
from ..config import settings
from ..deps import Client, enforce_message_scope, forbid_if_scoped, require_scope

router = APIRouter(prefix="/v1", tags=["whatsapp"])


def _audit(request: Request, action: str, target: str | None = None, **detail: Any) -> None:
    request.state.audit_action = action
    if target is not None:
        request.state.audit_target = target
    if detail:
        request.state.audit_detail = detail


# --------------------------------------------------------------------------- #
# Status
# --------------------------------------------------------------------------- #
@router.get("/status")
async def status(request: Request, client: Client = Depends(require_scope("read"))):
    """Pairing/connection state and local store counts (via `wacli doctor`)."""
    forbid_if_scoped(client)
    _audit(request, "status")
    return await wacli.doctor()


# --------------------------------------------------------------------------- #
# Sending
# --------------------------------------------------------------------------- #
class SendText(BaseModel):
    to: str = Field(..., description="recipient JID, phone number, or contact/group/chat name")
    message: str
    reply_to: str | None = None
    mentions: list[str] = []
    no_preview: bool = False


def _guard_writes():
    if settings.wacli_read_only:
        raise HTTPException(status_code=409, detail="service is in read-only mode (WACLI_READ_ONLY)")


@router.post("/send/text")
async def send_text(body: SendText, request: Request,
                    client: Client = Depends(require_scope("send"))):
    _guard_writes()
    _audit(request, "send.text", body.to, length=len(body.message))
    return await wacli.send_text(
        body.to, body.message, reply_to=body.reply_to,
        mentions=body.mentions, no_preview=body.no_preview,
    )


@router.post("/send/file")
async def send_file(request: Request,
                    to: str = Form(...),
                    caption: str | None = Form(None),
                    filename: str | None = Form(None),
                    mime: str | None = Form(None),
                    file: UploadFile = File(...),
                    client: Client = Depends(require_scope("send"))):
    _guard_writes()
    _audit(request, "send.file", to, filename=filename or file.filename)
    suffix = os.path.splitext(file.filename or "")[1]
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix, dir="/tmp")
    try:
        tmp.write(await file.read())
        tmp.flush()
        tmp.close()
        return await wacli.send_file(
            to, tmp.name, caption=caption,
            filename=filename or file.filename, mime=mime,
        )
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


# --------------------------------------------------------------------------- #
# Reading (live, via wacli against the local SQLite store)
# --------------------------------------------------------------------------- #
@router.get("/messages")
async def list_messages(request: Request,
                        chat: str | None = Query(None),
                        limit: int = Query(50, ge=1, le=500),
                        from_me: bool | None = Query(None),
                        before: str | None = Query(None),
                        after: str | None = Query(None),
                        client: Client = Depends(require_scope("read"))):
    chat, after = enforce_message_scope(client, chat, after)
    _audit(request, "messages.list", chat)
    return await wacli.messages_list(chat=chat, limit=limit, from_me=from_me,
                                     before=before, after=after)


@router.get("/messages/search")
async def search_messages(request: Request,
                          q: str = Query(..., min_length=1),
                          chat: str | None = Query(None),
                          sender: str | None = Query(None),
                          limit: int = Query(50, ge=1, le=500),
                          before: str | None = Query(None),
                          after: str | None = Query(None),
                          type: str | None = Query(None),
                          client: Client = Depends(require_scope("read"))):
    chat, after = enforce_message_scope(client, chat, after)
    _audit(request, "messages.search", chat, q=q)
    return await wacli.messages_search(q, chat=chat, sender=sender, limit=limit,
                                       before=before, after=after, msg_type=type)


@router.get("/messages/poll")
async def poll_messages(request: Request,
                        chat: str | None = Query(None),
                        after: str | None = Query(None, description="cursor — last Timestamp you saw"),
                        limit: int = Query(50, ge=1, le=500),
                        from_me: bool | None = Query(None),
                        timeout: float = Query(25.0, ge=1.0, le=60.0,
                                               description="seconds to hold the request waiting for new messages"),
                        client: Client = Depends(require_scope("read"))):
    """Long-poll for new messages.

    Holds the request open up to `timeout` seconds, probing wacli every 300ms;
    returns immediately when anything matches. Use the returned `cursor` as the
    next call's `after`; dedup on `MsgID` (cursor granularity is seconds).
    """
    chat, after = enforce_message_scope(client, chat, after)
    _audit(request, "messages.poll", chat)

    INTERVAL = 0.3
    deadline = asyncio.get_event_loop().time() + timeout
    cursor = after
    while True:
        if await request.is_disconnected():
            return {"messages": [], "cursor": cursor}
        data = await wacli.messages_list(chat=chat, limit=limit, from_me=from_me, after=cursor)
        msgs = data.get("messages") if isinstance(data, dict) else data
        msgs = msgs or []
        if msgs:
            try:
                cursor = max((m.get("Timestamp") for m in msgs if m.get("Timestamp")), default=cursor)
            except Exception:
                pass
            return {"messages": msgs, "cursor": cursor}
        if asyncio.get_event_loop().time() >= deadline:
            return {"messages": [], "cursor": cursor}
        await asyncio.sleep(INTERVAL)


@router.get("/media/{msg_id}")
async def get_media(msg_id: str, request: Request,
                    chat: str = Query(..., description="chat JID the message belongs to"),
                    client: Client = Depends(require_scope("read"))):
    """Download the media attached to a message (image/video/audio/document/sticker).

    Serves directly from `LocalPath` when sync already downloaded the file (no
    store-lock contention); otherwise falls back to `wacli media download`.
    """
    chat, _ = enforce_message_scope(client, chat, None)
    _audit(request, "media.download", chat, msg_id=msg_id)

    # 1) Read-only metadata lookup — does NOT need the store write lock.
    info = {}
    try:
        info = await wacli.messages_show(chat, msg_id) or {}
    except Exception:
        info = {}
    if isinstance(info, dict) and not info.get("MediaType"):
        raise HTTPException(status_code=404, detail="message has no media")
    mime = (info.get("MimeType") if isinstance(info, dict) else None) or "application/octet-stream"
    filename = (info.get("Filename") if isinstance(info, dict) else None) or f"{msg_id}.bin"

    # 2) If sync already wrote it to disk, serve directly — no lock contention.
    local = (info.get("LocalPath") if isinstance(info, dict) else "") or ""
    if local:
        path = local if os.path.isabs(local) else os.path.join(settings.wacli_store_dir, local)
        if os.path.isfile(path):
            with open(path, "rb") as f:
                blob = f.read()
            return Response(content=blob, media_type=mime,
                            headers={"Content-Disposition": f'inline; filename="{filename}"'})

    # 3) Fallback: ask wacli to fetch it now (write op; may contend with sync).
    import tempfile
    with tempfile.TemporaryDirectory(prefix="wacli-media-", dir="/tmp") as tmp:
        data = await wacli.media_download(chat, msg_id, tmp)
        files = sorted(os.listdir(tmp))
        if not files:
            raise HTTPException(status_code=404, detail="no media downloaded for this message")
        path = os.path.join(tmp, files[0])
        with open(path, "rb") as f:
            blob = f.read()
    if isinstance(data, dict):
        mime = data.get("MimeType") or data.get("mime_type") or mime
        filename = data.get("Filename") or data.get("filename") or files[0]
    return Response(content=blob, media_type=mime,
                    headers={"Content-Disposition": f'inline; filename="{filename}"'})


@router.get("/contacts")
async def search_contacts(request: Request,
                          q: str = Query(..., min_length=1, description="contact search query"),
                          client: Client = Depends(require_scope("read"))):
    forbid_if_scoped(client)
    _audit(request, "contacts.search", q=q)
    return await wacli.contacts_search(q)


@router.get("/chats")
async def list_chats(request: Request,
                     q: str | None = Query(None),
                     limit: int = Query(50, ge=1, le=500),
                     client: Client = Depends(require_scope("read"))):
    forbid_if_scoped(client)
    _audit(request, "chats.list")
    return await wacli.chats_list(query=q, limit=limit)


@router.get("/groups")
async def list_groups(request: Request,
                      q: str | None = Query(None),
                      limit: int = Query(50, ge=1, le=500),
                      client: Client = Depends(require_scope("read"))):
    forbid_if_scoped(client)
    _audit(request, "groups.list")
    return await wacli.groups_list(query=q, limit=limit)
