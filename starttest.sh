#!/usr/bin/env bash
set -euo pipefail

SESSION="mdhub-dev"
REPO_DIR="$(cd "$(dirname "$0")" && pwd)"

if ! command -v tmux >/dev/null 2>&1; then
    echo "tmux is not installed. Install it with:"
    echo "  sudo apt install tmux      # Debian/Ubuntu"
    echo "  sudo dnf install tmux      # Fedora"
    echo "  brew install tmux          # macOS"
    exit 1
fi

if tmux has-session -t "$SESSION" 2>/dev/null; then
    echo "Session '$SESSION' is already running, attaching..."
    exec tmux attach -t "$SESSION"
fi

echo "Starting Postgres and applying migrations..."
cd "$REPO_DIR"
docker compose up -d
source .venv/bin/activate
alembic upgrade head

BACKEND_CMD="source ${REPO_DIR}/.venv/bin/activate && uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"
FRONTEND_CMD="docker run --rm -v ${REPO_DIR}/web:/app -w /app --network host node:20-alpine npm run dev"

tmux new-session -d -s "$SESSION" -n backend -c "$REPO_DIR" "$BACKEND_CMD"
tmux new-window -t "$SESSION" -n frontend -c "$REPO_DIR" "$FRONTEND_CMD"
tmux new-window -t "$SESSION" -n shell -c "$REPO_DIR"

tmux select-window -t "$SESSION:backend"
exec tmux attach -t "$SESSION"
