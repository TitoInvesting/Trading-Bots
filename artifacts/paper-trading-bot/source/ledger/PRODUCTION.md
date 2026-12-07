# Batch 7: managed PostgreSQL production storage

This implements the approved revision: **production writes ledger records
directly to Replit-managed PostgreSQL**. There is no SQLite snapshot archive,
background upload, restore-on-start, or production schema migration script.
This remains paper trading only. No live broker is connected.

## Preview and production are separate

- Preview still uses `run.sh`, the original SQLite ledger, and the existing
  session-secret fallback. `DATABASE_URL` alone does not change that.
- Production uses `start_prod.sh`, which selects `LEDGER_BACKEND=postgres` and
  requires the managed `DATABASE_URL`. It refuses a missing schema, an invalid
  ledger chain, or missing account data rather than creating a new empty ledger.
- **Changes made later in SQLite Preview do not sync into PostgreSQL.**
  Likewise, production writes do not appear in Preview's SQLite ledger.
- The original SQLite data was left intact. An explicit one-time, verified
  transfer populated the empty **development** PostgreSQL database. It preserved
  row IDs and the exact hash-chain head. No existing destination rows were
  merged, overwritten or removed.

## Schema and first publication

`postgres_schema.py` is the PostgreSQL schema source for this Python app. It
derives tables, constraints and views from the unchanged `ledger_schema.sql`,
with explicit dialect conversions. Use `python3 postgres_schema.py --sql`
to review it. Apply changes to the **development** database; Replit Publish
compares that schema with production and applies the production changes.
Neither Gunicorn, the production launcher, nor the build creates tables.

Do not run the unused empty Drizzle schema against these tables. The merge
setup script installs Python dependencies and checks storage without that push.

The artifact's production command now runs the Python server instead of the
old static Vite placeholder. The deployment target is Reserved VM. Before
the first publication:

1. Review the development PostgreSQL records against the preserved SQLite
   ledger. Its `storage-status` output should have a valid, matching chain head.
2. In Publishing, confirm that the initial production database includes the
   verified development data. On publishing flows that expose an initial-data
   option, select it. Schema updates alone are **not** a later data sync.
3. Confirm production has `DASH_TOKEN` and `SESSION_SECRET` (or `DASH_SECRET`).
   Never put their values in code, arguments, or this document.
4. Leave `BARS_CSV` unset for dashboard-only operation. Setting it explicitly
   enables only the existing **paper** runner; its risk checks still apply.
5. Review the schema/data choices and click Publish yourself. No publication
   is performed by these scripts.

## Opt-in 24/7 live paper runner (`PAPER_LIVE_RUNNER=1`)

`PAPER_LIVE_RUNNER` is **OFF by default**. When `BARS_CSV` is unset and you
explicitly set `PAPER_LIVE_RUNNER=1` in Production Secrets alongside at least
one read-only market-data credential (`DATABENTO_API_KEY` for CME futures
and/or `ALPACA_CRYPTO_API_KEY` + `ALPACA_CRYPTO_SECRET_KEY` for crypto),
`start_prod.sh` launches `python3 service.py paper-runner` alongside Gunicorn
in a single background writer process:

- **Paper-only:** NEVER places orders with Alpaca, Databento, or any external
  broker. All simulated fills stay strictly inside `circuit_breaker.py` ->
  `paper_broker.py`, and any `live` account is unconditionally refused.
- **Starts PAUSED:** `startup()` writes a system-wide pause on every boot;
  nothing trades until you explicitly resume from the dashboard.
- **Cost-capped Databento polling:** Checks `metadata.get_dataset_range` and
  `metadata.get_cost` before every download, only fetches incremental
  timestamps after initial seed, and fails closed if per-fetch or daily cost
  caps would be exceeded.
- **Optional environment variables:** `ENABLE_CRYPTO_PAPER`, `CRYPTO_SYMBOLS`
  (default `BTC/USD,ETH/USD,DOGE/USD,SOL/USD`), `CRYPTO_BOT` (default
  `pullback`), `ENABLE_FUTURES_PAPER`, `FUTURES_SYMBOLS` (default `MNQ,MES`),
  `FUTURES_BOT` (default `pullback`), `FUTURES_RESAMPLE_MIN` (default `30`),
  and `PAPER_POLL_SECONDS` (default `60`).

`start_prod.sh` sets secure session cookies, checks storage before starting the
runner, and runs Gunicorn with one worker, four threads and a 60-second timeout.
If a configured runner or web process exits, the launcher stops its companion.

## Integrity and transaction rules

- The same ledger hash fields, canonical JSON, integer cents, validation,
  unique hashes and unique previous hashes are retained.
- All application writers take the same PostgreSQL transaction advisory lock.
  `BEGIN IMMEDIATE` in the existing code maps to that lock, so concurrent
  dashboard/runner writes cannot fork the chain or bypass serialized risk checks.
- PostgreSQL keeps foreign keys, CHECK/UNIQUE constraints and derived accounting
  views. Committed-capital rounding retains SQLite's half-away-from-zero rule;
  PostgreSQL floating-point ties-to-even would otherwise understate some cents.
- Append-only UPDATE/DELETE restrictions are enforced by the PostgreSQL adapter
  for every table protected by the original SQLite triggers. **There are no
  PostgreSQL triggers:** Replit Publish does not carry them to production.
  Direct SQL using owner credentials is outside this application guard; do not
  use it to edit ledger or risk history. Hash-chain verification detects changes
  to existing hashed entries, but is not protection against an owner rewriting
  the entire chain. Keep database credentials restricted.
- A primary PostgreSQL write failure fails the request; it is **not** reported
  as a successful local write with a failed background sync.

## Recovery and non-database files

Use Replit's production database recovery/settings for point-in-time recovery
and scheduled backups. Check their actual retention/settings before relying on
them. The PostgreSQL dashboard backup button points there; it does not archive
an unrelated local SQLite database.

The database now persists the ledger and all database-backed notes, statuses,
costs, predictions and checklists. Local heartbeat files, generated reports,
bars CSVs, manifests and arbitrary uploaded files are **not** made durable by
this change. Bundled research-note source files still ship with the code.
Re-provision a bars file after redeployment if you explicitly enable the runner.
Legacy standalone SQLite archive/share-copy utilities remain SQLite utilities,
not PostgreSQL backup tools.

## Checks

From this directory:

```sh
# All unit tests are offline; no PostgreSQL connection is required:
python3 -m unittest discover -p 'test_*.py'
gunicorn --version

# Explicitly check the managed DEVELOPMENT PostgreSQL connection:
LEDGER_BACKEND=postgres python3 service.py storage-status

# Integration check against DEVELOPMENT; all test rows are rolled back:
LEDGER_BACKEND=postgres python3 check_postgres.py
```

`sync-status` remains a compatibility alias for storage status. `db-push` and
`db-pull` explain that snapshot synchronization was replaced; they copy nothing.

`postgres_transfer.import_development` is a one-time development-data transition
utility, not part of startup. It refuses a nonempty destination and a corrupt
source, performs an atomic import, checks the resulting chain head, and preserves
the source SQLite file. Confirm the destination is development before invoking it.
Never use it as an automatic production import or merge tool.
