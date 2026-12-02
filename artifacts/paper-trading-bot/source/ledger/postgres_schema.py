"""Development schema source for the existing Python ledger, not a startup migration.

The unchanged SQLite schema defines the columns, constraints and views. Compile it
in RAM (no ledger rows are read), then emit PostgreSQL's equivalent. Apply in
development only; Replit Publish owns production schema changes.
"""
import functools
import os
import re
import sqlite3
from pathlib import Path


@functools.lru_cache(maxsize=1)
def catalog():
    schema = Path(__file__).with_name("ledger_schema.sql").read_text()
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(schema)
        objects = conn.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master "
            "WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY rowid").fetchall()
        tables = {}
        for kind, name, _, sql in objects:
            if kind == "table":
                tables[name] = {
                    "columns": tuple(r[1] for r in conn.execute(f'PRAGMA table_info("{name}")')),
                    "serial": bool(re.search(r"\bid\s+INTEGER PRIMARY KEY", sql, re.I)),
                }
        protected = frozenset(table for kind, _, table, _ in objects if kind == "trigger")
        return objects, tables, protected
    finally:
        conn.close()


def statements():
    """Only Publish-supported tables, indexes, constraints and views; no triggers."""
    out = []
    for kind, name, _, sql in catalog()[0]:
        if kind not in ("table", "view", "index"):
            continue
        sql = re.sub(r"--[^\n]*", "", sql)
        sql = re.sub(r"\bINTEGER PRIMARY KEY(?: AUTOINCREMENT)?", "SERIAL PRIMARY KEY", sql)
        sql = re.sub(r"\bREAL\b", "DOUBLE PRECISION", sql)
        if name == "open_positions":
            sql = sql.replace("HAVING ABS(net_quantity)",
                              "HAVING ABS(SUM(CASE o.side WHEN 'buy' THEN f.quantity ELSE -f.quantity END))")
        if name == "remaining_budget":
            sql = sql.replace("MIN(l.budget_cap_cents", "LEAST(l.budget_cap_cents")
        if name == "committed_capital":
            # PG float round uses ties-to-even; SQLite rounds halves away from
            # zero. Numeric round preserves the conservative committed cents.
            sql = """CREATE VIEW committed_capital AS
                SELECT p.account_id,
                       CAST(ROUND(CAST(SUM(ABS(p.net_quantity) * COALESCE(
                         (SELECT o.margin_per_unit_cents FROM orders o
                           WHERE o.account_id=p.account_id AND o.instrument=p.instrument
                             AND o.decision='approved' AND o.margin_per_unit_cents IS NOT NULL
                           ORDER BY o.id DESC LIMIT 1),0)) AS NUMERIC),0) AS INTEGER) AS committed_cents
                FROM open_positions p GROUP BY p.account_id"""
        out.append(sql.strip() + ";")
    return out


def apply_development():
    """Explicit, development-only schema setup. Never called by the app/server."""
    if os.environ.get("REPLIT_DEPLOYMENT") == "1":
        raise RuntimeError("Production schema changes must go through Replit Publish")
    import psycopg
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is required for development schema setup")
    with psycopg.connect(url, connect_timeout=10) as conn:
        # No partial schema and no silently accepted schema drift.
        existing = conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='public'").fetchall()
        expected = set(catalog()[1])
        if expected.intersection(r[0] for r in existing):
            raise RuntimeError("Ledger tables already exist; review development schema changes explicitly")
        for statement in statements():
            conn.execute(statement)


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--sql"]:
        print("\n\n".join(statements()))
    else:
        sys.exit("usage: python3 postgres_schema.py --sql (apply to DEVELOPMENT, then Publish)")
