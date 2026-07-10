#!/bin/bash
#
# startverification.sh — Start mdhub services in a single tmux window with split panes
#
# Creates a 2x2 pane layout:
#  ┌────────────────┬────────────────┐
#  │ 0: PostgreSQL  │ 1: FastAPI     │
#  ├────────────────┼────────────────┤
#  │ 2: Vite        │ 3: Bash prompt │
#  └────────────────┴────────────────┘
#
# Usage: ./startverification.sh
# Stop with: ./closeverification.sh
#

set -euo pipefail

# ============================================================================
# Configuration
# ============================================================================

PROJECT_DIR="/mnt/data/projects/mdhub"
SESSION_NAME="mdhub-verify"
COMPOSE_FILE="${PROJECT_DIR}/docker-compose.yml"

PORT_POSTGRES=5432
PORT_FASTAPI=8000
PORT_VITE=5173
PORT_PGWEB=8081

VITE_CONTAINER_NAME="mdhub-verify-vite"

URL_FASTAPI_HEALTH="http://localhost:${PORT_FASTAPI}/api/health"
URL_FRONTEND="http://localhost:${PORT_VITE}"
URL_PGWEB="http://localhost:${PORT_PGWEB}"

LOG_FILE="/tmp/mdhub-verify-$(date +%s).log"

# ============================================================================
# Helper Functions
# ============================================================================

log() {
    echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG_FILE"
}

error() {
    echo "[$(date '+%H:%M:%S')] [ERROR] $*" | tee -a "$LOG_FILE" >&2
    exit 1
}

session_exists() {
    tmux has-session -t "$1" 2>/dev/null
}

port_listening() {
    timeout 1 bash -c "</dev/tcp/127.0.0.1/$1" >/dev/null 2>&1
}

wait_for_port() {
    local port="$1"
    local service="$2"
    local max_wait="${3:-30}"
    local elapsed=0

    log "  Waiting for $service on port $port..."
    while ! port_listening "$port"; do
        if [ "$elapsed" -ge "$max_wait" ]; then
            error "$service on port $port did not start within ${max_wait}s"
        fi
        sleep 1
        elapsed=$((elapsed + 1))
    done
    log "  ✓ $service ready"
}

require_cmd() {
    command -v "$1" >/dev/null 2>&1 || error "Required command not found: $1"
}

attach_or_switch() {
    if [ -n "${TMUX:-}" ]; then
        log "Already inside tmux; switching client to session: $SESSION_NAME"
        tmux switch-client -t "$SESSION_NAME"
    else
        log "Attaching to tmux session: $SESSION_NAME"
        exec tmux attach-session -t "$SESSION_NAME"
    fi
}

# ============================================================================
# Preflight
# ============================================================================

mkdir -p "$(dirname "$LOG_FILE")"

require_cmd tmux
require_cmd docker

if [ ! -d "$PROJECT_DIR" ]; then
    error "Project directory not found: $PROJECT_DIR"
fi

if [ ! -f "$COMPOSE_FILE" ]; then
    error "docker-compose.yml not found: $COMPOSE_FILE"
fi

# ============================================================================
# Main
# ============================================================================

log "Starting mdhub verification environment..."

if session_exists "$SESSION_NAME"; then
    log "Session already exists: $SESSION_NAME"
    log "Reusing existing session."
    attach_or_switch
fi

log "Creating tmux session: $SESSION_NAME"
tmux new-session -d -s "$SESSION_NAME" -c "$PROJECT_DIR"

log "Splitting window into 2x2 panes..."
tmux split-window -h -t "$SESSION_NAME:0"
tmux split-window -v -t "$SESSION_NAME:0.0"
tmux split-window -v -t "$SESSION_NAME:0.1"
tmux select-layout -t "$SESSION_NAME:0" tiled

# Optional pane labels in status/message history
tmux select-pane -t "$SESSION_NAME:0.0" -T "PostgreSQL"
tmux select-pane -t "$SESSION_NAME:0.1" -T "FastAPI"
tmux select-pane -t "$SESSION_NAME:0.2" -T "Vite"
tmux select-pane -t "$SESSION_NAME:0.3" -T "Shell"

# ============================================================================
# Pane 0 (top-left): PostgreSQL
# ============================================================================

log "Starting PostgreSQL + pgweb in pane 0 (top-left)..."
tmux send-keys -t "$SESSION_NAME:0.0" "cd \"$PROJECT_DIR\" && docker compose -f \"$COMPOSE_FILE\" up postgres pgweb" Enter
sleep 3
wait_for_port "$PORT_POSTGRES" "PostgreSQL" 40
wait_for_port "$PORT_PGWEB" "pgweb" 40

# ============================================================================
# Pane 1 (top-right): FastAPI
# ============================================================================

log "Starting FastAPI in pane 1 (top-right)..."
tmux send-keys -t "$SESSION_NAME:0.1" "cd \"$PROJECT_DIR\" && source .venv/bin/activate && uvicorn app.main:app --host 127.0.0.1 --port ${PORT_FASTAPI} --reload" Enter
wait_for_port "$PORT_FASTAPI" "FastAPI" 40

# ============================================================================
# Pane 2 (bottom-left): Vite
# ============================================================================

log "Starting Vite in pane 2 (bottom-left)..."
# Remove any stale container left over from a previous ungraceful shutdown,
# otherwise it keeps the port bound and vite silently falls back to another port.
docker rm -f "$VITE_CONTAINER_NAME" >/dev/null 2>&1 || true
tmux send-keys -t "$SESSION_NAME:0.2" "cd \"$PROJECT_DIR/web\" && docker run --rm --name $VITE_CONTAINER_NAME -v \$(pwd):/app -w /app --network host node:20-alpine npm run dev" Enter
wait_for_port "$PORT_VITE" "Vite" 40

# ============================================================================
# Pane 3 (bottom-right): Bash prompt
# ============================================================================

log "Starting bash prompt in pane 3 (bottom-right)..."
tmux send-keys -t "$SESSION_NAME:0.3" "cd \"$PROJECT_DIR\"" Enter

# Focus the first pane by default
tmux select-pane -t "$SESSION_NAME:0.0"

# ============================================================================
# Open URLs
# ============================================================================

log "Opening URLs in browser..."
sleep 2
if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$URL_FASTAPI_HEALTH" >/dev/null 2>&1 &
    sleep 1
    xdg-open "$URL_FRONTEND" >/dev/null 2>&1 &
    sleep 1
    xdg-open "$URL_PGWEB" >/dev/null 2>&1 &
    log "✓ URLs opened in browser"
else
    log "⚠ xdg-open not available; open these URLs manually:"
    log "   FastAPI Health: $URL_FASTAPI_HEALTH"
    log "   Frontend: $URL_FRONTEND"
    log "   pgweb: $URL_PGWEB"
fi

# ============================================================================
# Summary
# ============================================================================

log ""
log "=========================================="
log "✓ All services started successfully!"
log "=========================================="
log ""
log "Session: $SESSION_NAME"
log ""
log "Pane layout:"
log "  ┌────────────────┬────────────────┐"
log "  │ 0: PostgreSQL  │ 1: FastAPI     │"
log "  ├────────────────┼────────────────┤"
log "  │ 2: Vite        │ 3: Bash        │"
log "  └────────────────┴────────────────┘"
log ""
log "Navigation inside tmux:"
log "  Ctrl+B + Arrow keys   Switch between panes"
log "  Ctrl+B Z              Zoom/unzoom current pane"
log "  Ctrl+B D              Detach from session"
log ""
log "Stop services:"
log "  ./closeverification.sh"
log ""
log "Log file:"
log "  $LOG_FILE"
log ""

attach_or_switch
