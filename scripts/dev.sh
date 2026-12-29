#!/usr/bin/env bash
# ==============================================================================
# Baseball Simulation: Unified Dev Startup Script
# Boots the Python Flask backend and the Expo web client concurrently.
# Cleanly shuts down both processes on Ctrl+C (SIGINT).
#
# The Expo client is vendored in this repo at frontend/app.
# Run from anywhere: ./scripts/dev.sh
# Override with: FRONTEND_DIR=/path/to/app ./scripts/dev.sh
# ==============================================================================

set -u

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$REPO_ROOT"
FRONTEND_DIR="${FRONTEND_DIR:-$REPO_ROOT/frontend/app}"
# 5050 avoids macOS AirPlay Receiver, which binds port 5000.
BACKEND_PORT="${PORT:-5050}"

# Color formatting
CYAN='\033[0;36m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

echo -e "${CYAN}======================================================================${NC}"
echo -e "${GREEN}⚾  STARTING BASEBALL SIMULATION FULL DEV ENVIRONMENT${NC}"
echo -e "${CYAN}======================================================================${NC}"

# Resolve a Python interpreter from the backend virtualenv
if [ -x "$BACKEND_DIR/.venv/bin/python" ]; then
  PYTHON="$BACKEND_DIR/.venv/bin/python"
elif [ -x "$BACKEND_DIR/venv/bin/python" ]; then
  PYTHON="$BACKEND_DIR/venv/bin/python"
else
  echo -e "${RED}Error: no Python virtualenv found at $BACKEND_DIR/.venv${NC}"
  echo -e "${YELLOW}Create one with: python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt${NC}"
  exit 1
fi

# Node/npx must be available for Expo
if ! command -v node >/dev/null 2>&1 || ! command -v npx >/dev/null 2>&1; then
  # Try to load nvm if Node is installed but not on PATH
  if [ -s "$HOME/.nvm/nvm.sh" ]; then
    # shellcheck disable=SC1090
    . "$HOME/.nvm/nvm.sh"
  elif [ -s "$HOME/.var/app/com.visualstudio.code/config/nvm/nvm.sh" ]; then
    # shellcheck disable=SC1090
    . "$HOME/.var/app/com.visualstudio.code/config/nvm/nvm.sh"
  fi
fi

if ! command -v node >/dev/null 2>&1 || ! command -v npx >/dev/null 2>&1; then
  echo -e "${RED}Error: Node.js (node/npx) was not found on PATH.${NC}"
  echo -e "${YELLOW}Install Node.js or load nvm before running this script.${NC}"
  exit 1
fi

if [ ! -d "$FRONTEND_DIR" ]; then
  echo -e "${RED}Error: Expo client not found at $FRONTEND_DIR${NC}"
  echo -e "${YELLOW}Expected the vendored client at $BACKEND_DIR/frontend/app.${NC}"
  echo -e "${YELLOW}Install its dependencies first: cd frontend/app && npm install${NC}"
  exit 1
fi

if [ ! -d "$FRONTEND_DIR/node_modules" ]; then
  echo -e "${YELLOW}⚠  No node_modules at $FRONTEND_DIR. Run: cd frontend/app && npm install${NC}"
fi

# Refuse to start if another dev server already owns a port (Expo would
# otherwise silently skip its dev server and leave you with a stale bundle).
port_in_use() {
  (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null
}

# Inside Flatpak (VS Code), /proc/net/tcp is shared with the host but host PIDs
# live in another PID namespace, so local PID scanning cannot find them.
# Delegate port cleanup to the host via flatpak-spawn when available.
kill_port_on_host() {
  local port="$1"
  command -v flatpak-spawn >/dev/null 2>&1 || return 1
  if [ -z "${FLATPAK_ID:-}" ] && [ ! -f /.flatpak-info ]; then
    return 1
  fi
  flatpak-spawn --host bash -c '
    port="$1"
    if command -v fuser >/dev/null 2>&1; then
      fuser -k "${port}/tcp" >/dev/null 2>&1 || true
    fi
    if command -v lsof >/dev/null 2>&1; then
      pids="$(lsof -ti "tcp:${port}" -sTCP:LISTEN 2>/dev/null || true)"
      if [ -n "$pids" ]; then
        kill -9 $pids 2>/dev/null || true
      fi
    fi
  ' _ "$port" >/dev/null 2>&1 || true
  return 0
}

# Kill processes listening on a TCP port without requiring fuser/lsof.
kill_port() {
  local port="$1"
  kill_port_on_host "$port" || true
  if command -v fuser >/dev/null 2>&1; then
    fuser -k "${port}/tcp" >/dev/null 2>&1 || true
  fi
  if command -v lsof >/dev/null 2>&1; then
    local pids
    pids="$(lsof -ti "tcp:${port}" -sTCP:LISTEN 2>/dev/null || true)"
    if [ -n "$pids" ]; then
      kill $pids 2>/dev/null || true
    fi
  fi
  if [ -r /proc/net/tcp ]; then
    local hex_port inodes inode fd link pid
    hex_port="$(printf '%04X' "$port")"
    inodes="$(awk -v p="$hex_port" '$4 == "0A" && $2 ~ ":"p"$" { print $10 }' /proc/net/tcp /proc/net/tcp6 2>/dev/null | sort -u)"
    for inode in $inodes; do
      for fd in /proc/[0-9]*/fd/*; do
        link="$(readlink "$fd" 2>/dev/null || true)"
        if [ "$link" = "socket:[$inode]" ]; then
          pid="${fd#/proc/}"
          pid="${pid%%/*}"
          kill -9 "$pid" 2>/dev/null || true
        fi
      done
    done
  fi
}

# If --force or -f is passed, kill any processes holding the ports
if [[ "${1:-}" == "--force" || "${1:-}" == "-f" ]]; then
  echo -e "${YELLOW}Freeing ports $BACKEND_PORT and 8081...${NC}"
  kill_port "$BACKEND_PORT"
  kill_port 8081
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    if ! port_in_use "$BACKEND_PORT" && ! port_in_use 8081; then
      break
    fi
    sleep 0.2
  done
fi

for port in "$BACKEND_PORT" 8081; do
  if port_in_use "$port"; then
    echo -e "${RED}Error: port $port is already in use.${NC}"
    echo -e "${YELLOW}Stop the process using it (e.g. an existing 'expo start'), or run:${NC}"
    echo -e "${GREEN}  npm run dev -- --force${NC}"
    echo -e "${YELLOW}  (or manually: fuser -k $port/tcp)${NC}"
    exit 1
  fi
done

# Each server runs in its own process group/session so shutdown can signal the
# whole tree, including detached npx/expo/metro children.
GROUP_PIDS=()
LAST_GROUP_PID=""

start_in_group() {
  local workdir="$1"
  shift
  if command -v setsid >/dev/null 2>&1; then
    setsid bash -c 'cd "$1" || exit 1; shift; exec "$@"' _ "$workdir" "$@" &
  else
    # macOS has no setsid; enable job control so each job gets its own PGID.
    set -m
    (
      cd "$workdir" || exit 1
      exec "$@"
    ) &
    set +m
  fi
  LAST_GROUP_PID=$!
  GROUP_PIDS+=("$LAST_GROUP_PID")
}

group_alive() {
  kill -0 -- "-$1" 2>/dev/null
}

cleanup() {
  trap - SIGINT SIGTERM EXIT
  echo -e "\n${YELLOW}🛑 Shutting down backend and frontend dev servers...${NC}"

  local pgid
  local attempts
  local alive

  if [ "${#GROUP_PIDS[@]}" -gt 0 ]; then
    # Ask every process group to stop gracefully first.
    for pgid in "${GROUP_PIDS[@]}"; do
      kill -TERM -- "-$pgid" 2>/dev/null || kill -TERM "$pgid" 2>/dev/null || true
    done

    # Bound the grace period: never block shutdown on a stubborn Metro/Expo child.
    attempts=0
    while [ "$attempts" -lt 20 ]; do
      alive=0
      for pgid in "${GROUP_PIDS[@]}"; do
        if group_alive "$pgid"; then
          alive=1
          break
        fi
      done
      [ "$alive" -eq 0 ] && break
      sleep 0.1
      attempts=$((attempts + 1))
    done

    # Force-stop anything still left in the groups.
    for pgid in "${GROUP_PIDS[@]}"; do
      if group_alive "$pgid"; then
        kill -KILL -- "-$pgid" 2>/dev/null || kill -KILL "$pgid" 2>/dev/null || true
      fi
    done
  fi

  # Catch any detached child that escaped its group and still owns a dev port.
  if port_in_use "$BACKEND_PORT"; then
    kill_port "$BACKEND_PORT"
  fi
  if port_in_use 8081; then
    kill_port 8081
  fi

  # Reap the tracked job leaders now that their groups are gone.
  if [ "${#GROUP_PIDS[@]}" -gt 0 ]; then
    for pgid in "${GROUP_PIDS[@]}"; do
      wait "$pgid" 2>/dev/null || true
    done
  fi

  echo -e "${GREEN}✅ All dev servers stopped cleanly.${NC}"
  exit 0
}

# Trap exit signals to ensure child processes are terminated
trap cleanup SIGINT SIGTERM EXIT

echo -e "\n${GREEN}[1/2] Launching Python Flask Backend on http://localhost:$BACKEND_PORT...${NC}"
start_in_group "$BACKEND_DIR" env PORT="$BACKEND_PORT" "$PYTHON" main.py
BACKEND_PID="$LAST_GROUP_PID"

# Wait briefly for backend to initialize
sleep 1.5

echo -e "${GREEN}[2/2] Launching Expo Web Frontend on http://localhost:8081...${NC}"
echo -e "${YELLOW}👉 In the browser, press Shift+D or tap 'DEV' to toggle live backend.${NC}\n"

start_in_group "$FRONTEND_DIR" npx expo start --web
FRONTEND_PID="$LAST_GROUP_PID"

# Wait for both processes
wait
