#!/usr/bin/env bash
# Keep WhatsApp messages syncing into the local store and POST live messages
# to the API's internal webhook. Waits for pairing if not yet authenticated.
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")"
export PATH="$HOME/.local/bin:$PATH"

set -a; [ -f .env ] && . ./.env; set +a
STORE="${WACLI_STORE_DIR:-$HOME/.local/state/wacli}"
export WACLI_STORE_DIR="$STORE"
# Route the WhatsApp connection through the residential HTTP proxy, if configured.
[ -n "${WACLI_PROXY:-}" ] && export HTTPS_PROXY="$WACLI_PROXY" HTTP_PROXY="$WACLI_PROXY"

while true; do
  if wacli doctor --json 2>/dev/null | grep -q '"authenticated":true'; then
    echo "[run-sync] authenticated; starting follow-sync (with media auto-download)"
    wacli sync --follow --download-media
    echo "[run-sync] sync exited (code $?); retrying in 10s"
  else
    echo "[run-sync] WhatsApp not paired yet."
    echo "[run-sync] In the 'shell' tmux window run:  wacli auth   (scan the QR with your phone)"
    echo "[run-sync] Re-checking in 15s..."
    sleep 15
    continue
  fi
  sleep 10
done
