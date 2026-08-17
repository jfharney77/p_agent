#!/usr/bin/env bash
# Shared helper: cd to project root, ensure .env and the Python env exist.
# Sourced by the start scripts; defines PY_RUN as the command prefix to run python tools.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_ROOT"

if [[ ! -f .env ]]; then
    echo "No .env found — creating one from .env.example (review it to change LLM provider/model)."
    cp .env.example .env
fi

if command -v uv >/dev/null 2>&1; then
    uv sync --quiet
    PY_RUN=(uv run)
else
    if [[ ! -d .venv ]]; then
        echo "Creating virtual environment in .venv ..."
        python3 -m venv .venv
    fi
    if [[ -f .venv/Scripts/activate ]]; then
        # shellcheck disable=SC1091
        source .venv/Scripts/activate
    else
        # shellcheck disable=SC1091
        source .venv/bin/activate
    fi
    pip install --quiet -e . 2>/dev/null || pip install --quiet .
    PY_RUN=()
fi
