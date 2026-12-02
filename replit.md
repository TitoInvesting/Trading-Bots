# Paper Trading Dashboard

A paper-only trading research dashboard with an append-only ledger, risk controls, account views, decisions, scorecards, and improvement notes. It does not connect to a live broker or move real money.

## Run & Operate

- The managed `artifacts/paper-trading-bot: web` workflow starts the imported Flask dashboard.
- Required secret: `DASH_TOKEN` — the password used to sign in.
- Session cookies use the workspace-managed `SESSION_SECRET` unless `DASH_SECRET` is explicitly set.
- Optional: `DASH_TOTP_SECRET` enables two-step login.
- `BARS_CSV` is intentionally unset by default, so the dashboard starts without a trading runner or market data.
- The SQLite ledger is stored under `artifacts/paper-trading-bot/source/ledger/data/`.
- Run the bundled tests with `cd artifacts/paper-trading-bot/source/ledger && python3 -m unittest discover -p 'test_*.py'`.

## Stack

- Python 3.13, Flask, and SQLite for the imported paper-trading app.
- The Replit workspace uses pnpm for its shared project tooling.

## Where things live

- `artifacts/paper-trading-bot/source/ledger/` — dashboard, paper broker, runner, append-only ledger, safeguards, research notes, and tests.
- `artifacts/paper-trading-bot/source/docs/1-Master-Plan.md` — the uploaded master plan.
- `artifacts/paper-trading-bot/run.sh` — preview launcher; it reuses `SESSION_SECRET` for Flask session signing.

## Architecture decisions

- Keep the uploaded Python app and its paper-trading logic intact instead of rewriting its ledger and risk controls.
- The runner is not started unless a bars CSV is configured; all order simulation goes through the paper broker.
- Live broker execution is not implemented in this project.

## Product

The dashboard supports account and P&L views, pause/resume controls, decisions, scorecards, improvements, shareable copies, backups, paper backtests, and a hash-chained ledger.

## User preferences

- Keep this project paper-trading only.

## Gotchas

- Set `DASH_TOKEN` in Replit Secrets before signing in.
- A real-data bars file is required before the runner starts. Synthetic/demo data is clearly labeled and is not market data.
- Before first publication, confirm that production includes the verified PostgreSQL development data and has the login secrets in place. Schema publication is not a later data sync.
- Production now uses the Gunicorn launcher with explicitly selected managed PostgreSQL; Preview still uses SQLite. These databases do not sync. See `source/ledger/PRODUCTION.md` under the paper-trading artifact for first-publication data and secret checks.
- The Python ledger's PostgreSQL schema is derived by `postgres_schema.py`; apply schema changes in development and let Publish manage production. Do not push the unused empty shared Drizzle schema over its tables.

## Pointers

- See the `pnpm-workspace` skill for workspace structure and shared project tooling.
