#!/bin/bash
set -e
pnpm install --frozen-lockfile
uv sync --frozen
# The Python ledger owns its SQL schema. The unused, empty Drizzle schema
# must not be pushed over its tables. Never run this script during publishing.
if [[ -n "${DATABASE_URL:-}" ]]; then
  (
    cd artifacts/paper-trading-bot/source/ledger
    LEDGER_BACKEND=postgres python3 service.py storage-status
  )
fi
