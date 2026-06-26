#!/usr/bin/env bash
# media-backfill.sh — pull media files for messages already in the store but
# missing on disk, for one or more chats.
#
# Stops live sync (and the watchdog) so the store lock is free; iterates over
# media-bearing messages in each chat; calls `wacli media download` for any
# whose file isn't already on disk; restarts sync + watchdog when done.
# Resumable — already-downloaded messages are skipped.
#
# Usage:
#   ./media-backfill.sh                          # default: the two bike-return groups
#   ./media-backfill.sh <jid> [<jid> ...]
#
# Env:
#   MEDIA_BACKFILL_INTERVAL  seconds between downloads (default 0.3)
#   MEDIA_BACKFILL_LIMIT     max messages scanned per chat (default 100000)
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")"
export PATH="$HOME/.local/bin:$PATH"
set -a; [ -f .env ] && . ./.env; set +a

INTERVAL=${MEDIA_BACKFILL_INTERVAL:-0.3}
LIMIT=${MEDIA_BACKFILL_LIMIT:-100000}
STORE="${WACLI_STORE_DIR:-$HOME/.local/state/wacli}"

if [ $# -eq 0 ]; then
  echo "usage: $0 <chat-jid> [<chat-jid> ...]" >&2
  exit 2
fi

log(){ echo "[$(date '+%F %T')] $*"; }

log "pausing watchdog + sync to free the store lock"
tmux respawn-pane -k -t wacli:watchdog 2>/dev/null || true
tmux respawn-pane -k -t wacli:sync     2>/dev/null || true
for _ in $(seq 1 30); do
  wacli doctor --json 2>/dev/null | grep -q '"lock_held":false' && { log "  lock free"; break; }
  sleep 1
done

resume(){
  log "restarting sync + watchdog"
  tmux send-keys -t wacli:sync     "./run-sync.sh"      C-m 2>/dev/null || true
  sleep 1
  tmux send-keys -t wacli:watchdog "./sync-watchdog.sh" C-m 2>/dev/null || true
}
trap 'resume' EXIT INT TERM

GRAND_OK=0; GRAND_FAIL=0; GRAND_TOTAL=0
for jid in "$@"; do
  jid_dir="${jid//@/_}"
  log "scanning $jid"

  listing=$(wacli messages list --chat "$jid" --limit "$LIMIT" --json 2>/dev/null \
    | STORE_DIR="$STORE" JID_DIR="$jid_dir" .venv/bin/python -c '
import sys, json, os
store   = os.environ["STORE_DIR"]
jid_dir = os.environ["JID_DIR"]
m = (json.load(sys.stdin).get("data") or {}).get("messages") or []
for x in m:
    if not x.get("MediaType"):
        continue
    mid = x.get("MsgID")
    if not mid:
        continue
    d = os.path.join(store, "media", jid_dir, mid)
    # already on disk if the msg dir contains at least one regular file
    # (failed downloads can leave an empty mediatype/ subdir behind)
    have_file = False
    if os.path.isdir(d):
        for root, _, files in os.walk(d):
            if files:
                have_file = True
                break
    if have_file:
        continue
    print(mid)
')
  if [ -z "$listing" ]; then
    log "  nothing missing for $jid"
    continue
  fi
  total=$(echo "$listing" | wc -l)
  log "  $total media to fetch for $jid (pacing ${INTERVAL}s)"
  GRAND_TOTAL=$((GRAND_TOTAL + total))

  i=0; chat_ok=0; chat_fail=0
  while IFS= read -r mid; do
    i=$((i+1))
    if wacli media download --chat "$jid" --id "$mid" --lock-wait 15s --json 2>/dev/null \
         | grep -q '"success":true'; then
      chat_ok=$((chat_ok+1))
    else
      chat_fail=$((chat_fail+1))
    fi
    if [ $((i % 25)) -eq 0 ] || [ "$i" -eq "$total" ]; then
      log "    $jid: $i/$total  ok=$chat_ok  fail=$chat_fail"
    fi
    sleep "$INTERVAL"
  done <<< "$listing"

  log "  done $jid: ok=$chat_ok  fail=$chat_fail"
  GRAND_OK=$((GRAND_OK + chat_ok))
  GRAND_FAIL=$((GRAND_FAIL + chat_fail))
done

log "==== SUMMARY ====  total=$GRAND_TOTAL  ok=$GRAND_OK  fail=$GRAND_FAIL"
