#!/usr/bin/env bash
# Run the FastAPI service (reads config from ~/.env).
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
export PATH="$HOME/.local/bin:$PATH"

# load .env for host/port (app also reads it directly via pydantic-settings)
set -a; [ -f .env ] && . ./.env; set +a
HOST="${API_HOST:-127.0.0.1}"
PORT="${API_PORT:-8765}"

echo "[run-api] starting uvicorn on ${HOST}:${PORT}"
# --proxy-headers + trusted localhost lets the audit log record the real client
# IP from X-Forwarded-For when fronted by the local nginx reverse proxy.
exec ./.venv/bin/uvicorn app.main:app --host "$HOST" --port "$PORT" \
    --no-server-header --proxy-headers --forwarded-allow-ips 127.0.0.1
