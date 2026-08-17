#!/usr/bin/env bash
# Run the personalization agent demo, creating the virtual environment first if needed.
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

if [[ ! -f .env ]]; then
    echo "No .env found — creating one from .env.example (edit it to change LLM provider/model)."
    cp .env.example .env
fi

if command -v uv >/dev/null 2>&1; then
    # uv creates/updates .venv from pyproject.toml/uv.lock as needed.
    uv sync
    exec uv run python main.py "$@"
fi

# Fallback without uv: plain venv + pip.
if [[ ! -d .venv ]]; then
    echo "Creating virtual environment in .venv ..."
    python3 -m venv .venv
    .venv/bin/pip install --upgrade pip
    .venv/bin/pip install .
fi
exec .venv/bin/python main.py "$@"
