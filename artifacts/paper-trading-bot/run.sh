#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"

# The imported dashboard signs its session cookie with DASH_SECRET. Reuse the
# workspace-managed session secret unless a dedicated DASH_SECRET is configured.
export DASH_SECRET="${DASH_SECRET:-${SESSION_SECRET:-}}"

exec bash "$APP_DIR/source/ledger/start.sh"
