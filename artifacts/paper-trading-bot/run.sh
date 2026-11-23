#!/usr/bin/env bash
set -euo pipefail

# The imported dashboard signs its session cookie with DASH_SECRET. Reuse the
# workspace-managed session secret unless a dedicated DASH_SECRET is configured.
export DASH_SECRET="${DASH_SECRET:-${SESSION_SECRET:-}}"

exec bash artifacts/paper-trading-bot/source/ledger/start.sh
