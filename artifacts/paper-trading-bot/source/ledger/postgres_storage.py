"""Small SQL/transaction adapter for the unchanged paper-ledger business logic.

Explicit opt-in: LEDGER_BACKEND=postgres. DATABASE_URL alone never redirects
Preview. No schema DDL, fallback to SQLite, snapshot upload, or restore occurs here.
"""
import os
import re
import sqlite3

from postgres_schema import catalog

WRITE_LOCK = 724013376  # common transaction lock: runner and dashboard serialize writes
_TOKENS = re.compile(r"('(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"|--[^\n]*|/\*.*?\*/)", re.S)


def enabled():
    backend = os.environ.get("LEDGER_BACKEND", "sqlite")
    if backend not in ("sqlite", "postgres"):
        raise RuntimeError("LEDGER_BACKEND must be sqlite or postgres")
    return backend == "postgres"


def translate(sql):
    """Translate the ledger's finite SQLite dialect; never interpolate values."""
    chunks = _TOKENS.split(sql.strip().rstrip(";"))
    for index in range(0, len(chunks), 2):
        chunks[index] = re.sub(r"\bIFNULL\b", "COALESCE", chunks[index], flags=re.I)
        chunks[index] = re.sub(r"\bIS NOT\s+\?", "IS DISTINCT FROM ?", chunks[index], flags=re.I)
        chunks[index] = re.sub(r"\bIS\s+\?", "IS NOT DISTINCT FROM ?", chunks[index], flags=re.I)
        chunks[index] = chunks[index].replace("?", "\x00")
    result = "".join(chunks).replace("%", "%%").replace("\x00", "%s")
    ignore = bool(re.match(r"INSERT OR IGNORE\b", result, re.I))
    replace = bool(re.match(r"INSERT OR REPLACE\b", result, re.I))
    result = re.sub(r"^INSERT OR (IGNORE|REPLACE)\b", "INSERT", result, flags=re.I)
    if ignore:
        result += " ON CONFLICT DO NOTHING"
    if replace:
        if not re.match(r"INSERT INTO market_closures\b", result, re.I):
            raise ValueError("unsupported REPLACE target")
        result += (" ON CONFLICT (date_et) DO UPDATE "
                   "SET close_et=EXCLUDED.close_et, note=EXCLUDED.note")
    return result


class Cursor:
    def __init__(self, raw, lastrowid=None):
        self.raw, self.lastrowid = raw, lastrowid

    @property
    def rowcount(self):
        return self.raw.rowcount

    def fetchone(self):
        return self.raw.fetchone()

    def fetchall(self):
        return self.raw.fetchall()

    def __iter__(self):
        return iter(self.raw)


class Connection:
    backend = "postgres"

    def __init__(self, raw):
        self._raw = raw
        self._read_only = False

    @property
    def in_transaction(self):
        from psycopg.pq import TransactionStatus
        return self._raw.info.transaction_status != TransactionStatus.IDLE

    def begin(self, *, read_only=False):
        if self.in_transaction:
            raise RuntimeError("transaction already open; commit or roll back first")
        self._read_only = read_only
        if read_only:
            self._raw.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        else:
            self._raw.execute("BEGIN")
            self._raw.execute("SELECT pg_advisory_xact_lock(%s)", (WRITE_LOCK,))

    def execute(self, sql, parameters=()):
        statement = sql.strip().rstrip(";")
        # The app has no dynamic SQL from request bodies; refuse multi-statements,
        # DDL, writable CTEs and alternate paths around append-only enforcement.
        code = "".join(_TOKENS.split(statement)[::2])
        if ";" in code:
            raise ValueError("one statement per execute is required")
        if statement.upper() == "BEGIN IMMEDIATE":
            self.begin()
            return Cursor(self._raw.cursor())
        command = statement.split(None, 1)[0].upper() if statement else ""
        if command not in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            raise ValueError("runtime schema changes and unsupported SQL are refused")
        protected = catalog()[2]
        match = re.match(r'(UPDATE|DELETE FROM)\s+"?(\w+)"?', statement, re.I)
        if match and match[2].lower() in protected:
            raise sqlite3.IntegrityError(f"{match[2]} is append-only")
        if command != "SELECT" and not self.in_transaction:
            self.begin()
        query = translate(statement)
        insert = re.match(r"INSERT(?: OR (?:IGNORE|REPLACE))? INTO\s+(\w+)", statement, re.I)
        serial = insert and catalog()[1].get(insert[1].lower(), {}).get("serial")
        if serial:
            query += " RETURNING id"
        # SQLite binds bool as integer; the original schema uses integer flags.
        raw = self._raw.execute(query, tuple(int(v) if isinstance(v, bool) else v for v in parameters))
        row = raw.fetchone() if serial else None
        return Cursor(raw, row[0] if row else None)

    def commit(self):
        # Read-only report helpers occasionally call commit; keep their consistent
        # read transaction open until the report's explicit rollback/close.
        if not self._read_only:
            self._raw.commit()

    def rollback(self):
        self._raw.rollback()
        self._read_only = False

    def close(self):
        self._raw.close()

    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        if kind:
            self.rollback()
        else:
            self.commit()
        return False


def connect():
    import psycopg
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("LEDGER_BACKEND=postgres requires DATABASE_URL; no SQLite fallback")
    try:
        raw = psycopg.connect(url, autocommit=True, connect_timeout=10,
                              options="-c search_path=public -c statement_timeout=30000 -c lock_timeout=15000")
    except psycopg.Error:
        raise RuntimeError("PostgreSQL connection failed; check managed database configuration") from None
    return Connection(raw)


def check_schema(conn):
    """Read-only startup checks. Publish, never the server, creates PG objects."""
    expected = {name for kind, name, _, _ in catalog()[0] if kind in ("table", "view")}
    actual = {r[0] for r in conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema='public'")}
    if not expected.issubset(actual):
        raise RuntimeError("PostgreSQL ledger schema is missing; apply it in development, then Publish")
    import ledger_chain
    valid, _ = ledger_chain.verify_chain(conn)
    if not valid:
        raise RuntimeError("Ledger hash-chain verification failed; refusing startup")


def status(db_path):
    import ledger_chain
    conn = ledger_chain.open_db(db_path)
    try:
        valid, bad_id = ledger_chain.verify_chain(conn)
        return dict(backend="postgres" if enabled() else "sqlite", chain_valid=valid,
                    first_bad_id=bad_id, chain_head=ledger_chain.chain_head(conn),
                    entries=conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0],
                    log_events=conn.execute("SELECT COUNT(*) FROM log_events").fetchone()[0])
    finally:
        conn.close()
