#!/usr/bin/env bash
# One command for the host (Replit "Run" or a Reserved VM): sets up the ledger, starts the bot runner if a bars file is
# set, then runs the dashboard in the foreground. Secrets (DASH_TOKEN, DASH_SECRET, DASH_TOTP_SECRET, ...) come from the
# host's secrets manager, never from this file.
set -u
cd "$(dirname "$0")"
export HOST="${HOST:-0.0.0.0}"
export PORT="${PORT:-8080}"
export LEDGER_DB="${LEDGER_DB:-./data/ledger.db}"
export NOTES_DIR="${NOTES_DIR:-./research_notes}"
export HEARTBEAT="${HEARTBEAT:-./data/heartbeat.json}"
mkdir -p "$(dirname "$LEDGER_DB")"
python3 service.py init
if [ -n "${BARS_CSV:-}" ]; then
  python3 service.py runner &
else
  echo "BARS_CSV not set: dashboard only, the bot runner is NOT running."
fi
exec python3 service.py dashboard
