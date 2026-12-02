#!/usr/bin/env bash
# Stop all mdhub services safely, in reverse order, then close the tmux session.
#   1. backend  : Ctrl-C (uvicorn shuts down cleanly)
#   2. frontend : docker stop (Vite container)
#   3. pgweb    : docker compose stop
#   4. postgres : docker compose stop (data is kept in the volume)
set -uo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SESSION="mdhub"
cd "$DIR"

wait_port_free() {
  local port=$1 tries=0
  while (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; do
    tries=$((tries + 1))
    [ "$tries" -gt 30 ] && { echo "Port $port is still in use after 30 s."; return 1; }
    sleep 1
  done
}

# Report unfinished jobs (see scripts/job_report.py). Only jobs that started in
# the last 15 minutes are waited for; older ones are reported as HUERFANA.
python3 "$DIR/scripts/job_report.py" report
active=$(python3 "$DIR/scripts/job_report.py" active 2>/dev/null || echo 0)
if [ "${active:-0}" -gt 0 ]; then
  echo "Waiting up to 60 s for the $active ACTIVA job(s) to finish."
  for _ in $(seq 60); do
    sleep 1
    active=$(python3 "$DIR/scripts/job_report.py" active 2>/dev/null || echo 0)
    [ "${active:-0}" -eq 0 ] && break
  done
fi

echo "1/4 backend: stopping uvicorn"
backend_pane=$(tmux list-panes -t "$SESSION" -F '#{pane_title} #{pane_id}' 2>/dev/null | awk '/^backend/{print $NF; exit}')
if [ -n "${backend_pane:-}" ]; then
  tmux send-keys -t "$backend_pane" C-c
else
  pkill -INT -f "uvicorn app.main:app" 2>/dev/null
fi
wait_port_free 8000 && echo "    backend stopped"

echo "2/4 frontend: stopping Vite container"
# Find the container by its command (it may have a random name when started by hand).
found=0
for id in $(docker ps -q --filter ancestor=node:20-alpine 2>/dev/null); do
  if docker inspect -f '{{.Config.Cmd}}' "$id" 2>/dev/null | grep -q 'npm run dev'; then
    docker stop "$id" >/dev/null 2>&1 && echo "    frontend container $id stopped" && found=1
  fi
done
[ "$found" -eq 0 ] && echo "    no frontend container found"
wait_port_free 5173 && echo "    port 5173 free"

echo "3/4 pgweb: stopping"
docker compose stop pgweb >/dev/null 2>&1 && echo "    pgweb stopped"

echo "4/4 postgres: stopping (data kept)"
docker compose stop postgres >/dev/null 2>&1 && echo "    postgres stopped"

if tmux has-session -t "$SESSION" 2>/dev/null; then
  tmux kill-session -t "$SESSION" && echo "tmux session '$SESSION' closed."
fi
echo "All services stopped."
