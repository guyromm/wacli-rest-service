"""API-key generation and verification."""
from __future__ import annotations

import hashlib
import secrets

TOKEN_PREFIX = "wak_"          # wacli api key
VALID_SCOPES = {"read", "send", "admin"}


def generate_token() -> tuple[str, str, str]:
    """Return (full_token, sha256_hex, display_prefix).

    Only the full token is ever shown to the operator; we persist the hash
    and a short prefix (for identifying the key in listings/audit).
    """
    body = secrets.token_urlsafe(32)
    token = f"{TOKEN_PREFIX}{body}"
    return token, hash_token(token), token[:12]


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def parse_scopes(raw: str | list[str]) -> list[str]:
    items = raw.split(",") if isinstance(raw, str) else list(raw)
    scopes = sorted({s.strip().lower() for s in items if s.strip()})
    bad = [s for s in scopes if s not in VALID_SCOPES]
    if bad:
        raise ValueError(f"invalid scope(s): {', '.join(bad)}; valid: {', '.join(sorted(VALID_SCOPES))}")
    return scopes
