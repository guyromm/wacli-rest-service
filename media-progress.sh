#!/usr/bin/env bash
# Watch media-download progress: how many messages with media have been
# downloaded to disk (LocalPath populated) vs total seen.
#
#   ./media-progress.sh                       # default: both bike-return groups
#   ./media-progress.sh <jid> [<jid> ...]     # any chat JIDs
#   MEDIA_PROGRESS_INTERVAL=15 ./media-progress.sh
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")"
export PATH="$HOME/.local/bin:$PATH"

INTERVAL=${MEDIA_PROGRESS_INTERVAL:-30}
LIMIT=${MEDIA_PROGRESS_LIMIT:-10000}

if [ $# -eq 0 ]; then
  echo "usage: $0 <chat-jid> [<chat-jid> ...]" >&2
  exit 2
fi

stats(){  # echoes "<files_on_disk>/<media_messages_seen>" for the given chat JID
  jid="$1"
  total=$(wacli messages list --chat "$jid" --limit "$LIMIT" --json 2>/dev/null | .venv/bin/python -c '
import sys, json
m = (json.load(sys.stdin).get("data") or {}).get("messages") or []
print(sum(1 for x in m if x.get("MediaType")))
')
  # truth on disk: a directory per msg_id under <store>/media/<chat-dir>/
  dir="${WACLI_STORE_DIR:-$HOME/.local/state/wacli}/media/${jid//@/_}"
  have=$(find "$dir" -type f 2>/dev/null | wc -l)
  echo "${have:-0}/${total:-0}"
}

echo "[$(date '+%F %T')] media-progress: $# chat(s), interval=${INTERVAL}s"
prev=0
while true; do
  ts=$(date '+%F %T')
  have=0; tot=0; per_chat=""
  for jid in "$@"; do
    s=$(stats "$jid")
    h=${s%/*}; t=${s#*/}
    have=$(( have + ${h:-0} ))
    tot=$(( tot + ${t:-0} ))
    short=$(echo "$jid" | sed 's/@.*//;s/^\(.\{10\}\).*\(.\{6\}\)$/\1…\2/')
    per_chat="${per_chat}  ${short}: ${s}"
  done
  pct=$(( tot > 0 ? 100 * have / tot : 0 ))
  delta=$(( have - prev ))
  echo "[$ts]  total $have/$tot (${pct}%, +${delta})${per_chat}"
  prev=$have
  sleep "$INTERVAL"
done
