#!/usr/bin/env bash
# Start all mdhub services in ONE tmux window, as five tiled panes:
#   postgres : database container, with its logs
#   pgweb    : database browser on http://localhost:8081, with its logs
#   backend  : FastAPI on http://localhost:8000 (runs migrations first)
#   frontend : Vite dev server on http://localhost:5173 (in Docker)
#   shell    : plain shell in the project folder
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SESSION="mdhub"
WINDOW="$SESSION:mdhub"

command -v tmux >/dev/null || { echo "tmux is not installed"; exit 1; }
command -v docker >/dev/null || { echo "docker is not installed"; exit 1; }

if tmux has-session -t "$SESSION" 2>/dev/null; then
  echo "Session '$SESSION' already running. Attaching."
  exec tmux attach -t "$SESSION"
fi

# Ports must be free (otherwise the services were started outside tmux).
for port in 8000 5173; do
  if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
    echo "Port $port is already in use. Stop that process first (or run end.sh)."
    exit 1
  fi
done

HEALTHY='until docker inspect -f "{{.State.Health.Status}}" mdhub-postgres-1 2>/dev/null | grep -q healthy; do sleep 1; done'

# One window, first pane = postgres, then split for the others.
COLS=$(tput cols 2>/dev/null || echo 200)
ROWS=$(tput lines 2>/dev/null || echo 50)
if [ "$COLS" -lt 80 ] || [ "$ROWS" -lt 24 ]; then
  echo "Terminal is ${COLS}x${ROWS}; the five panes need at least 80x24. Enlarge the window and retry."
  exit 1
fi
# If anything fails while building the layout, remove the half-built session.
trap 'echo "start.sh failed while building the panes; removing session $SESSION."; tmux kill-session -t "$SESSION" 2>/dev/null; exit 1' ERR
tmux new-session -d -s "$SESSION" -n mdhub -c "$DIR" -x "$COLS" -y "$ROWS"
tmux set-option -t "$SESSION" pane-border-status top
tmux set-option -t "$SESSION" pane-border-format " #{pane_title} "

# Re-tile after every split so each new pane gets room (avoids "no space for new pane").
split() { tmux split-window -t "$WINDOW" -c "$DIR" -P -F '#{pane_id}' && tmux select-layout -t "$WINDOW" tiled; }
P_PG=$(tmux display-message -p -t "$WINDOW" '#{pane_id}')
tmux select-layout -t "$WINDOW" tiled
P_PGWEB=$(split)
P_BACKEND=$(split)
P_FRONTEND=$(split)
P_SHELL=$(split)
tmux select-layout -t "$WINDOW" tiled

tmux select-pane -t "$P_PG" -T "postgres"
tmux select-pane -t "$P_PGWEB" -T "pgweb  :8081"
tmux select-pane -t "$P_BACKEND" -T "backend  :8000"
tmux select-pane -t "$P_FRONTEND" -T "frontend  :5173"
tmux select-pane -t "$P_SHELL" -T "shell"

tmux send-keys -t "$P_PG" \
  "docker compose up -d postgres && docker compose logs -f postgres" C-m
tmux send-keys -t "$P_PGWEB" \
  "$HEALTHY; docker compose up -d pgweb && docker compose logs -f pgweb" C-m
tmux send-keys -t "$P_BACKEND" \
  "$HEALTHY; source .venv/bin/activate && alembic upgrade head && uvicorn app.main:app --reload --host 127.0.0.1 --port 8000" C-m
tmux send-keys -t "$P_FRONTEND" \
  "docker run --rm --name mdhub-web -v \"$DIR/web\":/app -w /app --network host node:20-alpine npm run dev" C-m

tmux select-pane -t "$P_SHELL"
echo "Started session '$SESSION': one window, five panes (postgres, pgweb, backend, frontend, shell)."
trap - ERR
if [ -n "${NO_ATTACH:-}" ]; then
  echo "NO_ATTACH set: not attaching. Attach with: tmux attach -t $SESSION"
  exit 0
fi
exec tmux attach -t "$SESSION"
