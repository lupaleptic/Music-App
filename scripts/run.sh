#!/usr/bin/env bash
# Start the app at http://127.0.0.1:8765 and open it in your browser.
set -euo pipefail
cd "$(dirname "$0")/.."
source .venv/bin/activate
PORT="${PORT:-8765}"
( sleep 2 && open "http://127.0.0.1:${PORT}" ) >/dev/null 2>&1 &
cd backend
exec python -m musicapp --port "$PORT"
