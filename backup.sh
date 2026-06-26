#!/bin/bash
# Daily backup of the wacli SQLite stores -> zstd -> Hetzner storage box (rclone).
# Same style as poshmark.bck.sh (rclone rcat hetzner-$(hostname):), but runs as a
# `while true` daily loop — used in the tmux 'backup' window.
#
#   ./backup.sh        # run the daily loop
#   ./backup.sh once   # one-shot backup now
#
# Remote lives in ~/.config/rclone/rclone.conf ([hetzner-$(hostname)]).
# Restore:  rclone cat hetzner-$(hostname):/FILE | zstd -dc | tar -C /restore -x
set -o pipefail
cd "$(dirname "$(readlink -f "$0")")"
export PATH="$HOME/.local/bin:$PATH"
set -a; [ -f .env ] && . ./.env; set +a

PY="$HOME/.venv/bin/python"
STORE="${WACLI_STORE_DIR:-$HOME/.local/state/wacli}"
SVC="$HOME/.local/state/wacli-api/service.db"
LEVEL="${BACKUP_ZSTD_LEVEL:-12}"

function rclone_rcat_fn() {
    fn="$1"
    rclone rcat hetzner-$(hostname):/$fn
}

# Consistent SQLite snapshot via the online-backup API — safe while sync writes (WAL).
function snapshot() {
    "$PY" - "$1" "$2" <<'PY'
import sqlite3, sys
s = sqlite3.connect(sys.argv[1]); d = sqlite3.connect(sys.argv[2])
with d:
    s.backup(d)
s.close(); d.close()
PY
}

function do_backup() {
    local tmp fn
    tmp="$(mktemp -d)"; trap "rm -rf '$tmp'" RETURN
    [ -f "$STORE/wacli.db"   ] && snapshot "$STORE/wacli.db"   "$tmp/wacli.db"      # messages/chats/contacts/groups
    [ -f "$STORE/session.db" ] && snapshot "$STORE/session.db" "$tmp/session.db"    # device/session keys (avoids re-pair)
    [ -f "$SVC"              ] && snapshot "$SVC"              "$tmp/service.db"     # API keys + audit
    fn='wacli-'$(hostname)-$(date +'%Y-%m-%d').tar.zst
    echo "[backup] $(date '+%F %T') -> hetzner-$(hostname):/$fn"
    tar -C "$tmp" -cf - . | zstd -T0 "-${LEVEL}" -q | pv | rclone_rcat_fn "$fn"
    echo "[backup] done ($(date '+%F %T')): $fn"
}

if [ "${1:-}" = "once" ]; then
    do_backup
else
    while true; do
        do_backup || echo "[backup] FAILED $(date '+%F %T')"
        sleep 86400
    done
fi
