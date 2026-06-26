#!/usr/bin/env bash
# Live wacli store monitor: counts + latest timestamp per type, refreshed once
# a minute via watch. Used as a tmux window (see tmux.sh).
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")"
export PATH="$HOME/.local/bin:$PATH"
set -a; [ -f .env ] && . ./.env; set +a
exec watch -n 60 -t "/home/whatsapp/.venv/bin/python /home/whatsapp/monitor.py"
