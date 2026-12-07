#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
mkdir -p data
export LEDGER_DB="${LEDGER_DB:-data/ledger.db}"
export HEARTBEAT="${HEARTBEAT:-data/heartbeat.json}"
export BACKUP_DIR="${BACKUP_DIR:-data/backups}"
export DASH_SECURE_COOKIE="${DASH_SECURE_COOKIE:-1}"
export DASH_SECRET="${DASH_SECRET:-${SESSION_SECRET:-}}"
# Fail closed: a production app must never silently use ephemeral SQLite.
export LEDGER_BACKEND=postgres
if [[ -z "${DATABASE_URL:-}" ]]; then
  echo "Production requires Replit-managed DATABASE_URL. No SQLite fallback." >&2
  exit 1
fi
# Read-only schema/hash checks; no DDL, snapshot restore or automatic data import.
python3 service.py storage-status --require-data
runner_pid=""
cleanup() {
  if [[ -n "$runner_pid" ]]; then kill "$runner_pid" 2>/dev/null || true; fi
}
trap cleanup EXIT TERM INT
if [[ -n "${BARS_CSV:-}" ]]; then
  python3 service.py runner &
  runner_pid=$!
elif [[ "${PAPER_LIVE_RUNNER:-0}" == "1" ]] && { [[ -n "${DATABENTO_API_KEY:-}" ]] || { [[ -n "${ALPACA_CRYPTO_API_KEY:-}" ]] && [[ -n "${ALPACA_CRYPTO_SECRET_KEY:-}" ]]; }; }; then
  python3 service.py paper-runner &
  runner_pid=$!
  echo "Started paper-only paper-runner for Futures/Crypto (starts PAUSED until resumed on dashboard)"
else
  echo "BARS_CSV not set and PAPER_LIVE_RUNNER!=1: dashboard only, the paper runner is NOT running."
fi
# Without a runner, exec gives Gunicorn ownership of signals.
if [[ -z "$runner_pid" ]]; then
  exec gunicorn --workers 1 --threads 4 --bind "0.0.0.0:${PORT:-8080}" --timeout 60 wsgi:app
fi
gunicorn --workers 1 --threads 4 --bind "0.0.0.0:${PORT:-8080}" --timeout 60 wsgi:app &
web_pid=$!
trap 'kill "$web_pid" "$runner_pid" 2>/dev/null || true' EXIT
trap 'kill "$web_pid" "$runner_pid" 2>/dev/null || true' TERM INT
# A dead runner or web process must not leave a misleading healthy service.
wait -n "$web_pid" "$runner_pid"
exit 1
