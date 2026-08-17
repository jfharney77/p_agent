#!/usr/bin/env bash
# Start the MCP tool server (streamable HTTP on port 8100).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/ensure_env.sh"

exec "${PY_RUN[@]}" python mcp_server.py
