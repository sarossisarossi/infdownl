#!/bin/bash
#
# closeverification.sh — Stop mdhub services started by startverification.sh
#
# Stops the tmux session (which kills all panes and their processes)
# and tears down docker compose services.
#
# Usage: ./closeverification.sh
# Idempotent — safe to run multiple times
#

set -euo pipefail

# ============================================================================
# Configuration
# ============================================================================

PROJECT_DIR="/mnt/data/projects/mdhub"
SESSION_NAME="mdhub-verify"
VITE_CONTAINER_NAME="mdhub-verify-vite"
LOG_FILE="/tmp/mdhub-verify-$(date +%s).log"

# ============================================================================
# Helper Functions
# ============================================================================

log() {
    echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG_FILE"
}

session_exists() {
    tmux has-session -t "$1" 2>/dev/null
}

# ============================================================================
# Main
# ============================================================================

log "Stopping mdhub verification environment..."
mkdir -p "$(dirname "$LOG_FILE")"

# Kill tmux session (stops all panes and their processes)
if session_exists "$SESSION_NAME"; then
    log "Killing tmux session: $SESSION_NAME"
    tmux kill-session -t "$SESSION_NAME"
    sleep 1
    log "✓ Tmux session killed"
else
    log "⚠ Session '$SESSION_NAME' not found (may have been stopped already)"
fi

# Stop the named Vite container directly. It's a bare `docker run` (not part
# of docker compose), so killing the tmux pane can leave it running in the
# background and squatting port 5173 on the next start.
if docker ps -a --format '{{.Names}}' 2>/dev/null | grep -qx "$VITE_CONTAINER_NAME"; then
    log "Stopping Vite container: $VITE_CONTAINER_NAME"
    docker rm -f "$VITE_CONTAINER_NAME" >/dev/null 2>&1
    log "✓ Vite container removed"
else
    log "⚠ Vite container '$VITE_CONTAINER_NAME' not found (may have been stopped already)"
fi

# Stop docker compose (kills postgres and other compose services)
log "Stopping docker compose services..."
if [ -d "$PROJECT_DIR" ] && [ -f "$PROJECT_DIR/docker-compose.yml" ]; then
    cd "$PROJECT_DIR"
    if docker compose ps 2>/dev/null | grep -q "Up"; then
        docker compose down
        log "✓ Docker compose services stopped"
    else
        log "⚠ No running docker compose services found"
    fi
else
    log "⚠ Project directory or docker-compose.yml not found"
fi

# ============================================================================
# Summary
# ============================================================================

log ""
log "=========================================="
log "✓ All services stopped!"
log "=========================================="
log ""
log "To restart:"
log "  ./startverification.sh"
log ""
log "Logs: $LOG_FILE"
log ""
