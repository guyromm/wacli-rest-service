#!/usr/bin/env bash
# (Re-)pair WhatsApp using the device label/platform from .env, so the linked
# device shows a non-revealing name. WhatsApp renders it as
# "<WACLI_DEVICE_PLATFORM> (<WACLI_DEVICE_LABEL>)" e.g. "Google Chrome (Mac OS X)".
#
# Device identity is registered at link time, so to CHANGE it on an already
# linked account, relink:   ./wacli-auth.sh --relink
#
# This script stops the live sync (which otherwise holds the store lock) before
# pairing and restarts it afterwards, so there's no lock tug-of-war.
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")"
export PATH="$HOME/.local/bin:$PATH"
set -a; [ -f .env ] && . ./.env; set +a
# Pair THROUGH the residential proxy so the device links from the Israeli IP.
[ -n "${WACLI_PROXY:-}" ] && export HTTPS_PROXY="$WACLI_PROXY" HTTP_PROXY="$WACLI_PROXY"

SESSION="wacli"

echo "[wacli-auth] device label:    ${WACLI_DEVICE_LABEL:-<wacli default>}"
echo "[wacli-auth] device platform: ${WACLI_DEVICE_PLATFORM:-DESKTOP}"

stop_sync() {
  echo "[wacli-auth] stopping live sync to free the store lock..."
  pkill -f "run-sync.sh"          2>/dev/null || true   # the auto-restart loop
  pkill -f "wacli sync --follow"  2>/dev/null || true   # the sync process
  for _ in $(seq 1 15); do
    wacli doctor --json 2>/dev/null | grep -q '"lock_held":false' && { echo "[wacli-auth] store lock released."; return 0; }
    sleep 1
  done
  echo "[wacli-auth] WARNING: store still locked; pairing may fail."
}

start_sync() {
  if tmux has-session -t "$SESSION" 2>/dev/null; then
    tmux send-keys -t "$SESSION:sync" C-c 2>/dev/null || true
    tmux send-keys -t "$SESSION:sync" "./run-sync.sh" C-m
    echo "[wacli-auth] live sync restarted in tmux window $SESSION:sync"
  else
    echo "[wacli-auth] NOTE: tmux session '$SESSION' not running — start it with ./tmux.sh (or ./run-sync.sh)"
  fi
}

stop_sync

if [ "${1:-}" = "--relink" ]; then
  echo "[wacli-auth] logging out the current linked device first..."
  wacli auth logout || true
  shift
fi

echo "[wacli-auth] starting pairing — scan the QR in WhatsApp > Linked Devices > Link a device"
wacli auth "$@"
rc=$?

echo "[wacli-auth] pairing finished (exit $rc)."
start_sync
exit $rc
