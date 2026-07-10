# Verification Scripts for mdhub

Two bash scripts for starting and stopping local development services in a single tmux window with split panes.

## Quick Start

```bash
# Start all services in one tmux window with 4 split panes
./startverification.sh

# Stop all services and kill the tmux session
./closeverification.sh
```

## What These Scripts Do

### startverification.sh

Launches a tmux session named `mdhub-verify` with **one window split into 4 panes** (2x2 grid):

```
┌────────────────┬────────────────┐
│ 0: PostgreSQL  │ 1: FastAPI     │
├────────────────┼────────────────┤
│ 2: Vite        │ 3: Bash prompt │
└────────────────┴────────────────┘
```

**Each pane shows live service output:**
- **Pane 0 (top-left)**: PostgreSQL running `docker compose up postgres`
- **Pane 1 (top-right)**: FastAPI backend running uvicorn on localhost:8000
- **Pane 2 (bottom-left)**: Vite dev server running on localhost:5173
- **Pane 3 (bottom-right)**: Bash prompt for manual commands

**Also:**
- Waits for each service to be ready before declaring success
- Opens browser URLs automatically (via xdg-open)
- Logs all activity with timestamps to `/tmp/mdhub-verify-<timestamp>.log`
- Handles idempotency: kills any existing `mdhub-verify` session before starting fresh

### closeverification.sh

Gracefully stops everything:
1. Kills the tmux session (which terminates all panes and their processes)
2. Runs `docker compose down` to stop PostgreSQL and other compose services
3. Idempotent — safe to run multiple times

## Usage

### Start Everything

```bash
cd /mnt/data/projects/mdhub
./startverification.sh
```

Output:
```
[14:35:42] Starting mdhub verification environment...
[14:35:42] Creating tmux session: mdhub-verify
[14:35:42] Splitting window into 2x2 panes...
[14:35:42] Starting PostgreSQL in pane 0 (top-left)...
[14:35:45] Waiting for service PostgreSQL on port 5432...
[14:35:46] ✓ PostgreSQL ready
[14:35:46] Starting FastAPI in pane 1 (top-right)...
[14:35:47] Waiting for service FastAPI on port 8000...
[14:35:49] ✓ FastAPI ready
[14:35:49] Starting Vite in pane 2 (bottom-left)...
[14:35:50] Waiting for service Vite on port 5173...
[14:35:52] ✓ Vite ready
[14:35:52] Starting bash prompt in pane 3 (bottom-right)...
[14:35:52] Opening URLs in browser...
[14:35:54] ✓ URLs opened in browser

==========================================
✓ All services started successfully!
==========================================

Session: mdhub-verify

Pane layout:
  ┌────────────────┬────────────────┐
  │ 0: PostgreSQL  │ 1: FastAPI     │
  ├────────────────┼────────────────┤
  │ 2: Vite        │ 3: Bash        │
  └────────────────┴────────────────┘

Navigation:
  Ctrl+B ↑/↓/←/→     Switch between panes
  Ctrl+B Z            Zoom/unzoom pane
  Ctrl+B D            Detach

Attach to session:
  tmux attach-session -t mdhub-verify

Stop services:
  ./closeverification.sh

Logs: /tmp/mdhub-verify-1720619742.log
```

### Attach to the Session

```bash
tmux attach-session -t mdhub-verify
```

### Navigate Between Panes

Once attached, use these keyboard shortcuts (all start with `Ctrl+B`):

| Shortcut | Action |
|----------|--------|
| `Ctrl+B ↑` | Move to pane above |
| `Ctrl+B ↓` | Move to pane below |
| `Ctrl+B ←` | Move to pane left |
| `Ctrl+B →` | Move to pane right |
| `Ctrl+B Z` | Zoom current pane (fullscreen) |
| `Ctrl+B Z` | Unzoom (go back to grid) |
| `Ctrl+B D` | Detach from session (services keep running) |
| `Ctrl+B C` | Create a new window (optional) |
| `Ctrl+B ,` | Rename current window (optional) |

### Monitor Individual Services

While attached, switch to each pane to see its live output:
- **Pane 0**: PostgreSQL logs (docker compose up output)
- **Pane 1**: FastAPI logs (uvicorn startup + requests)
- **Pane 2**: Vite logs (dev server + build output)
- **Pane 3**: Bash prompt for manual commands (e.g., `curl`, `psql`, `pytest`)

### Stop All Services

```bash
./closeverification.sh
```

Output:
```
[14:40:15] Stopping mdhub verification environment...
[14:40:15] Killing tmux session: mdhub-verify
[14:40:16] ✓ Tmux session killed
[14:40:16] Stopping docker compose services...
[14:40:18] ✓ Docker compose services stopped

==========================================
✓ All services stopped!
==========================================

To restart:
  ./startverification.sh

Logs: /tmp/mdhub-verify-1720619758.log
```

## Configuration

Both scripts have clear configuration blocks at the top for easy customization:

**startverification.sh:**
```bash
PROJECT_DIR="/mnt/data/projects/mdhub"
SESSION_NAME="mdhub-verify"
PORT_POSTGRES=5432
PORT_FASTAPI=8000
PORT_VITE=5173
URL_FASTAPI_HEALTH="http://localhost:${PORT_FASTAPI}/api/health"
URL_FRONTEND="http://localhost:${PORT_VITE}"
```

**closeverification.sh:**
```bash
PROJECT_DIR="/mnt/data/projects/mdhub"
SESSION_NAME="mdhub-verify"
```

## Dependencies

### Required

- **bash** — shell interpreter
- **tmux** — terminal multiplexer (pane splitting)
- **docker** — container runtime
- **docker-compose** — orchestration (for postgres)
- **timeout** — standard Unix utility (port polling)
- **curl** — optional (for manual testing after startup)

### Optional

- **xdg-open** — automatically open URLs in browser (if not available, URLs are printed to stdout)

### Verify Dependencies

```bash
# Check tmux
tmux -V

# Check docker and docker-compose
docker --version
docker compose version

# Check xdg-open (optional)
which xdg-open
```

## Environment

Both scripts assume:
- **OS**: Linux (Ubuntu/Debian/RHEL/etc.)
- **Project location**: `/mnt/data/projects/mdhub`
- **Python venv**: `/mnt/data/projects/mdhub/.venv`
- **Frontend**: `/mnt/data/projects/mdhub/web`
- **Docker Compose**: `/mnt/data/projects/mdhub/docker-compose.yml`

If your setup differs, edit the `PROJECT_DIR` and `SESSION_NAME` variables at the top of each script.

## Troubleshooting

### Port Already in Use

If a service fails to start because its port is already in use:

```bash
# Find the process using port 8000
lsof -i :8000

# Kill it
kill -9 <PID>
```

Or run the close script and then retry start:
```bash
./closeverification.sh
sleep 2
./startverification.sh
```

### Session Already Exists

If you see `session already exists` error:

```bash
# Kill the existing session manually
tmux kill-session -t mdhub-verify

# Then start again
./startverification.sh
```

Or just run the start script — it **automatically kills any existing session** for idempotency.

### Docker Compose Error

If `docker compose up` fails:

1. Check Docker is running: `docker ps`
2. Check the compose file exists: `ls -la docker-compose.yml`
3. Review compose logs: `docker compose logs`
4. Rebuild if needed: `docker compose build`

### Services Not Ready

If a service doesn't become ready within 30 seconds, the start script will exit with an error message showing which port wasn't listening. Check:

1. Manually: `ss -tlnp | grep 8000` (FastAPI) or `5173` (Vite) or `5432` (Postgres)
2. Pane output: Attach to the session and switch to that pane's output
3. Logs: `tail -f /tmp/mdhub-verify-*.log`

### Detach from Session Without Stopping Services

To detach (leave services running in background):
```
Ctrl+B, D
```

To reattach:
```bash
tmux attach-session -t mdhub-verify
```

## Exit Codes

- **0**: Success
- **1**: Failure (missing dependency, port not ready, service startup failed, etc.)

## Logs

Each execution creates a timestamped log file:
```bash
/tmp/mdhub-verify-<TIMESTAMP>.log
```

View logs:
```bash
tail -f /tmp/mdhub-verify-*.log
```

Clean up old logs:
```bash
rm /tmp/mdhub-verify-*.log
```

## Advanced: Customize Commands

Edit the service commands in the scripts if you need different behavior:

**startverification.sh** (no command variables — commands are inline):
```bash
# Pane 0: PostgreSQL
tmux send-keys -t "$SESSION_NAME:0.0" "cd ${PROJECT_DIR} && docker compose up postgres" Enter

# Pane 1: FastAPI
tmux send-keys -t "$SESSION_NAME:0.1" "cd ${PROJECT_DIR} && source .venv/bin/activate && uvicorn app.main:app --host 127.0.0.1 --port ${PORT_FASTAPI} --reload" Enter

# Pane 2: Vite
tmux send-keys -t "$SESSION_NAME:0.2" "cd ${PROJECT_DIR}/web && docker run --rm -v \$(pwd):/app -w /app --network host node:20-alpine npm run dev" Enter
```

## Why 2x2 Panes?

- **Pane 0 (PostgreSQL)**: Watch database startup and errors
- **Pane 1 (FastAPI)**: Watch API requests and server logs
- **Pane 2 (Vite)**: Watch frontend build and hot-reload
- **Pane 3 (Bash)**: Run ad-hoc commands (`curl`, `psql`, `pytest`, etc.) without affecting the other services

You can navigate freely with arrow keys and still see all services live.

---

**Created**: 2026-07-10  
**Scripts**: `/mnt/data/projects/mdhub/startverification.sh`, `/mnt/data/projects/mdhub/closeverification.sh`
