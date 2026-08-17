#!/usr/bin/env bash
# Stop the MCP server, agent service, and React dev server.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PID_FILE="$PROJECT_ROOT/logs/pids"

stopped=0

if [[ -f "$PID_FILE" ]]; then
    while IFS= read -r pid; do
        [[ -n "$pid" ]] || continue
        if kill -0 "$pid" 2>/dev/null; then
            kill "$pid" 2>/dev/null || true
            echo "Stopped PID $pid (from logs/pids)"
            stopped=1
        fi
    done <"$PID_FILE"
    rm -f "$PID_FILE"
fi

# Fallback: kill by port if the PID file was missing or stale.
# 8100 = MCP server, 8101 = agent service (uvicorn), 5173 = Vite dev server.
for port in 8100 8101 5173; do
    if command -v lsof >/dev/null 2>&1; then
        pids="$(lsof -ti tcp:"$port" 2>/dev/null || true)"
        for pid in $pids; do
            kill "$pid" 2>/dev/null || true
            echo "Stopped PID $pid (port $port)"
            stopped=1
        done
    fi
done

if [[ "$stopped" -eq 0 ]]; then
    echo "No running processes found."
fi
