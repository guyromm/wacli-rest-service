#!/usr/bin/env bash
# Start (or attach to) the 'wacli' tmux session that runs the whole stack as
# the 'whatsapp' user: the REST API, the live sync->webhook process, and a
# free shell for pairing/admin. PostgreSQL is NOT managed here (it runs as its
# own service).
#
#   ./tmux.sh            start if needed, then attach (when on a TTY)
#   ./tmux.sh start      start if needed, do not attach
#   ./tmux.sh stop       kill the session
#   ./tmux.sh status     show session/windows
set -euo pipefail

SESSION="wacli"
DIR="$(dirname "$(readlink -f "$0")")"
export PATH="$HOME/.local/bin:$PATH"
cd "$DIR"

start() {
  if tmux has-session -t "$SESSION" 2>/dev/null; then
    echo "[tmux.sh] session '$SESSION' already running."
    return 0
  fi
  echo "[tmux.sh] creating session '$SESSION'..."

  # window 0: REST API
  tmux new-session -d -s "$SESSION" -n api -c "$DIR"
  tmux source-file "$HOME/.tmux.conf" 2>/dev/null || true   # lock window/pane names
  tmux send-keys -t "$SESSION:api" "./run-api.sh" C-m

  # window 1: live sync -> webhook (waits for pairing)
  tmux new-window -t "$SESSION" -n sync -c "$DIR"
  tmux send-keys -t "$SESSION:sync" "./run-sync.sh" C-m

  # window 2: interactive shell for `wacli auth`, `wacli-admin`, etc.
  tmux new-window -t "$SESSION" -n shell -c "$DIR"
  tmux send-keys -t "$SESSION:shell" \
    "echo 'Pair WhatsApp:  wacli auth   |  Mint a key:  ./wacli-admin keys create --name NAME --scopes read,send'" C-m

  # window 3: live store monitor (counts + latest ts, refreshed once a minute)
  tmux new-window -t "$SESSION" -n monitor -c "$DIR"
  tmux send-keys -t "$SESSION:monitor" "./monitor.sh" C-m

  # window 4: daily backup loop (snapshots -> zstd -> rclone storage box)
  tmux new-window -t "$SESSION" -n backup -c "$DIR"
  tmux send-keys -t "$SESSION:backup" "./backup.sh" C-m

  # window 5: sync watchdog (restarts a stuck/stale sync)
  tmux new-window -t "$SESSION" -n watchdog -c "$DIR"
  tmux send-keys -t "$SESSION:watchdog" "./sync-watchdog.sh" C-m

  # window 6: Claude (continues the most recent conversation)
  tmux new-window -t "$SESSION" -n claude -c "$DIR"
  tmux send-keys -t "$SESSION:claude" "claude --dangerously-skip-permissions --continue" C-m

  tmux select-window -t "$SESSION:shell"
  echo "[tmux.sh] started. Windows: api, sync, shell, monitor, backup, watchdog, claude."
}

case "${1:-attach}" in
  start)  start ;;
  stop)   tmux kill-session -t "$SESSION" 2>/dev/null && echo "[tmux.sh] stopped." || echo "[tmux.sh] not running." ;;
  status) tmux has-session -t "$SESSION" 2>/dev/null \
            && tmux list-windows -t "$SESSION" \
            || echo "[tmux.sh] session '$SESSION' not running." ;;
  restart) tmux kill-session -t "$SESSION" 2>/dev/null || true; start ;;
  attach|"") start; if [ -t 1 ]; then tmux attach -t "$SESSION"; else
              echo "[tmux.sh] not a TTY; attach with:  tmux attach -t $SESSION"; fi ;;
  *) echo "usage: $0 {attach|start|stop|restart|status}"; exit 2 ;;
esac
