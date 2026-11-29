#!/usr/bin/env bash
# Start both already-installed applications against the configured local demo DB.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ! -f .env ]]; then
  echo 'Create .env from .env.example and configure DATABASE_URL and SECRET_KEY first.' >&2
  exit 1
fi
if ! command -v curl >/dev/null; then
  echo 'curl is required to check backend readiness.' >&2
  exit 1
fi
startup_timeout=${DEMO_STARTUP_TIMEOUT_SECONDS:-180}
if [[ ! "$startup_timeout" =~ ^[1-9][0-9]{0,3}$ ]]; then
  echo 'DEMO_STARTUP_TIMEOUT_SECONDS must be a positive integer (1–9999).' >&2
  exit 1
fi
poetry run alembic upgrade head
poetry run python -m backend.app.seed_demo --demo
poetry run uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 &
backend_pid=$!
frontend_pid=
cleanup() {
  if [[ -n "$frontend_pid" ]]; then
    kill "$frontend_pid" 2>/dev/null || true
  fi
  kill "$backend_pid" 2>/dev/null || true
  if [[ -n "$frontend_pid" ]]; then
    wait "$frontend_pid" 2>/dev/null || true
  fi
  wait "$backend_pid" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
echo 'Waiting for FastAPI startup and PostgreSQL (local model initialization may take time)...'
deadline=$((SECONDS + startup_timeout))
while true; do
  if ! kill -0 "$backend_pid" 2>/dev/null; then
    echo 'Backend exited before becoming ready. Check its terminal output.' >&2
    exit 1
  fi
  if curl --fail --silent --max-time 2 http://127.0.0.1:8000/health/db >/dev/null; then
    break
  fi
  if (( SECONDS >= deadline )); then
    echo 'Backend readiness timed out. Check PostgreSQL and AI model configuration.' >&2
    exit 1
  fi
  sleep 1
done
echo 'AI adapter readiness:'
curl --fail --silent --max-time 5 http://127.0.0.1:8000/health/ai || true
echo
(cd frontend && exec npm run dev) &
frontend_pid=$!
echo 'Open http://127.0.0.1:5173 after both processes start. Ctrl+C stops the demo.'
wait -n "$backend_pid" "$frontend_pid"
