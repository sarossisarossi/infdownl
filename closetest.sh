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
    tmux kill-session -t "$SESSION"
fi

# kill-session returns as soon as the signal is sent, not once panes have
# actually exited -- poll briefly so the check below isn't a false negative.
for _ in 1 2 3 4 5; do
    tmux has-session -t "$SESSION" 2>/dev/null || break
    sleep 1
done

if tmux has-session -t "$SESSION" 2>/dev/null; then
    echo "FAIL: tmux session '$SESSION' is still running"
    exit 1
fi
echo "OK: tmux session '$SESSION' is closed"

# The frontend runs as `docker run --network host ... node:20-alpine`, so its
# port lives on the host directly -- killing the tmux pane doesn't guarantee
# the container (and the port it holds) actually stops.
frontend_containers="$(docker ps --filter "ancestor=node:20-alpine" -q)"
if [ -n "$frontend_containers" ]; then
    docker stop $frontend_containers >/dev/null
fi

# Vite auto-increments past its default port (5173) if one's busy, so there's
# no fixed number of ports to check -- scan whatever's actually listening at
# or above it and free every one, not just a hardcoded handful.
VITE_PORT_START=5173
list_vite_ports() {
    ss -ltn 2>/dev/null | awk 'NR>1{print $4}' | grep -oE '[0-9]+$' | sort -un \
        | awk -v start="$VITE_PORT_START" '$1>=start'
}

stuck_ports="$(list_vite_ports)"
if [ -n "$stuck_ports" ]; then
    while read -r port; do
        pid="$(ss -ltnp "sport = :$port" 2>/dev/null | grep -oP 'pid=\K[0-9]+' | head -1)"
        if [ -n "$pid" ]; then
            kill -9 "$pid" 2>/dev/null || true
            echo "Freed port $port (killed pid $pid)"
        fi
    done <<< "$stuck_ports"
fi

remaining="$(list_vite_ports)"
if [ -n "$remaining" ]; then
    echo "FAIL: ports still in use: $(echo "$remaining" | tr '\n' ' ')"
    exit 1
fi
echo "OK: all Vite ports closed"

cd "$REPO_DIR"
docker compose down

running="$(docker compose ps --status running -q)"
if [ -n "$running" ]; then
    echo "FAIL: containers still running:"
    docker compose ps --status running
    exit 1
fi
echo "OK: Postgres stopped, no containers running"
