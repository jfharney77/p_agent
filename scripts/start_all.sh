#!/usr/bin/env bash
# Start all three services: MCP server + agent service in the background
# (logs in logs/), React frontend in the foreground. Ctrl-C stops everything.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
mkdir -p "$PROJECT_ROOT/logs"

PID_FILE="$PROJECT_ROOT/logs/pids"

PIDS=()
cleanup() {
    echo
    echo "Stopping services..."
    for pid in "${PIDS[@]}"; do
        kill "$pid" 2>/dev/null || true
    done
    wait 2>/dev/null || true
    rm -f "$PID_FILE"
}
trap cleanup SIGINT SIGTERM EXIT

echo "Starting MCP server (logs/mcp.log) ..."
"$SCRIPT_DIR/start_mcp.sh" >"$PROJECT_ROOT/logs/mcp.log" 2>&1 &
PIDS+=($!)

# Give the MCP server a moment to bind before the agent service loads tools from it.
sleep 2

echo "Starting agent service (logs/backend.log) ..."
"$SCRIPT_DIR/start_backend.sh" >"$PROJECT_ROOT/logs/backend.log" 2>&1 &
PIDS+=($!)

echo "Starting frontend — UI at http://localhost:5173"
"$SCRIPT_DIR/start_frontend.sh" &
PIDS+=($!)

# PID file for scripts/stop_all.sh: mcp, backend, frontend — one per line.
printf '%s\n' "${PIDS[@]}" >"$PID_FILE"

# Frontend output streams to this terminal; Ctrl-C triggers cleanup.
wait ${PIDS[2]}
