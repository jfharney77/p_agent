#!/usr/bin/env bash
# Start the FastAPI agent service on 127.0.0.1:8101 (it serves customer profiles; keep it local).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/ensure_env.sh"

exec "${PY_RUN[@]}" uvicorn server:app --reload --host 127.0.0.1 --port 8101
