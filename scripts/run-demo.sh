#!/usr/bin/env bash
# Start both already-installed applications against the configured local demo DB.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ! -f .env ]]; then
  echo 'Create .env from .env.example and configure DATABASE_URL and SECRET_KEY first.' >&2
  exit 1
fi
poetry run alembic upgrade head
poetry run python -m backend.app.seed_demo --demo
poetry run uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 &
backend_pid=$!
(cd frontend && exec npm run dev) &
frontend_pid=$!
cleanup() {
  kill "$backend_pid" "$frontend_pid" 2>/dev/null || true
  wait "$backend_pid" "$frontend_pid" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
echo 'Open http://127.0.0.1:5173 after both processes start. Ctrl+C stops the demo.'
wait -n "$backend_pid" "$frontend_pid"
