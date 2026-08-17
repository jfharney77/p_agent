#!/usr/bin/env bash
# Start the FastAPI agent service on port 8101.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/ensure_env.sh"

exec "${PY_RUN[@]}" uvicorn server:app --reload --host 0.0.0.0 --port 8101
