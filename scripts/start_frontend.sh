#!/usr/bin/env bash
# Start the React dev server (Vite) on port 5173.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_ROOT/frontend"

if [[ ! -d node_modules ]]; then
    npm install
fi

exec npm run dev
