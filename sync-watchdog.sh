#!/usr/bin/env bash
# Watchdog for the wacli live sync.
#
# `wacli sync --follow` can wedge in a "Disconnected / Reconnecting…" loop while
# the process stays alive — so run-sync.sh's restart-on-exit never fires and the
# gateway goes silently stale. This supervisor restarts sync when it detects the
# stuck loop (or a stale store with no progress).
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")"
export PATH="$HOME/.local/bin:$PATH"
set -a; [ -f .env ] && . ./.env; set +a

INTERVAL=${WATCHDOG_INTERVAL:-120}    # seconds between checks
HARDCAP=${WATCHDOG_HARDCAP:-1800}     # backstop: restart if store this stale AND not advancing
GRACE=${WATCHDOG_GRACE:-200}          # quiet period after a restart (let catch-up begin)
LOG="$HOME/.local/state/wacli-api/watchdog.log"
mkdir -p "$(dirname "$LOG")"

note(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

newest_epoch(){
  wacli messages list --limit 1 --json 2>/dev/null | .venv/bin/python -c '
import sys, json, datetime
try:
    m=(json.load(sys.stdin).get("data") or {}).get("messages") or []
    print(int(datetime.datetime.fromisoformat(m[0]["Timestamp"].replace("Z","+00:00")).timestamp()))
except Exception:
    print(0)
'
}

restart(){
  note "RESTART sync — reason: $1"
  tmux respawn-pane -k -t wacli:sync 2>/dev/null || true
  sleep 1
  tmux send-keys -t wacli:sync "./run-sync.sh" C-m
  sleep "$GRACE"
}

note "watchdog started (interval=${INTERVAL}s hardcap=${HARDCAP}s)"
prev=0
while true; do
  # never fight a manual (re-)pair
  if pgrep -f "wacli auth" >/dev/null 2>&1; then sleep "$INTERVAL"; prev=0; continue; fi

  n=$(newest_epoch); now=$(date +%s); age=$(( now - n ))
  last=$(tmux capture-pane -t wacli:sync -p 2>/dev/null | tr '\r' '\n' | grep -v '^$' | tail -1)

  if printf '%s' "$last" | grep -qiE 'reconnect|disconnected'; then
    restart "stuck reconnect loop (last: ${last})"; prev=0; continue
  fi
  if [ "$n" -gt 0 ] && [ "$age" -gt "$HARDCAP" ] && [ "$n" -eq "$prev" ]; then
    restart "store stale ${age}s with no progress"; prev=0; continue
  fi
  prev=$n
  sleep "$INTERVAL"
done
