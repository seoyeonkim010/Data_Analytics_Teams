#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -x .venv/bin/uvicorn ] || [ ! -d frontend/node_modules ]; then
  printf 'Run ./scripts/setup.sh first.\n' >&2
  exit 1
fi
npm --prefix frontend run build
printf '\nHypothesis Office: http://localhost:8000\n'
exec .venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
