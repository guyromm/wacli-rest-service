"""FastAPI application: password-protected REST API around wacli.

Service data (API keys + audit log) lives in a local SQLite DB; WhatsApp data
lives in wacli's own store and is read live via the CLI.
"""
from __future__ import annotations

import json
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import db
from .deps import AuthError
from .routers import admin, api
from .wacli import WacliError


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.open_db()
    yield
    await db.close_db()


app = FastAPI(
    title="wacli REST API",
    version="0.1.0",
    description="Password-protected HTTP access to a linked WhatsApp account via wacli.",
    lifespan=lifespan,
)


@app.exception_handler(AuthError)
async def _auth_error(request: Request, exc: AuthError):
    headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else {}
    return JSONResponse({"detail": exc.detail}, status_code=exc.status, headers=headers)


@app.exception_handler(WacliError)
async def _wacli_error(request: Request, exc: WacliError):
    return JSONResponse(
        {"detail": exc.message, "wacli_stderr": exc.stderr or None, "exit_code": exc.exit_code},
        status_code=502,
    )


@app.middleware("http")
async def audit_middleware(request: Request, call_next):
    start = time.monotonic()
    response = await call_next(request)
    duration_ms = int((time.monotonic() - start) * 1000)

    path = request.url.path
    if path in ("/healthz", "/", "/docs", "/openapi.json", "/redoc") or path.startswith("/docs"):
        return response

    try:
        detail = json.dumps(getattr(request.state, "audit_detail", {}) or {})
        await db.execute(
            """INSERT INTO audit_log
                 (client_id, client_name, method, path, action, target, status, duration_ms, remote_addr, detail)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                getattr(request.state, "client_id", None),
                getattr(request.state, "client_name", None),
                request.method,
                path,
                getattr(request.state, "audit_action", None),
                getattr(request.state, "audit_target", None),
                response.status_code,
                duration_ms,
                request.client.host if request.client else None,
                detail,
            ),
        )
    except Exception:
        # never let auditing break a request
        pass
    return response


@app.get("/healthz", tags=["meta"])
async def healthz():
    """Liveness probe — does not require auth and does not touch WhatsApp."""
    try:
        await db.fetchrow("SELECT 1 AS ok")
        db_ok = True
    except Exception:
        db_ok = False
    return {"status": "ok" if db_ok else "degraded", "db": db_ok, "version": app.version}


app.include_router(api.router)
app.include_router(admin.router)
