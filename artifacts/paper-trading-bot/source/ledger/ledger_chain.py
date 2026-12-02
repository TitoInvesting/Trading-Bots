"""Hash chain helper for the ledger `entries` table (patched 2026-11-08 from the 2026-10-28 draft).

Each entry stores the SHA-256 hash of its own fields plus the previous entry's hash.
Changing any old entry breaks every hash after it, so verify_chain() finds it.
This protects against silent edits and bugs, not against someone who rewrites the
whole chain; keep backups and store the latest hash (chain_head) somewhere separate,
then pass it back as expected_head when verifying.

Patches in this version:
  * append_entry checks types before hashing. SQLite's INTEGER column turns 5.0 or '5'
    into the integer 5, which used to make verify_chain report a false tamper alarm.
  * append_entry refuses to run inside someone else's transaction, because the chain
    head must be read under the write lock (BEGIN IMMEDIATE).
  * open_db() turns on foreign keys, which SQLite leaves off for every new connection.
  * chain_head() and verify_chain(expected_head=...) catch deleted or truncated tails.
  * The schema now has UNIQUE(prev_hash), so the database itself refuses a fork.
"""
import hashlib
import json
import sqlite3
from datetime import datetime, timezone

GENESIS = "GENESIS"
FIELDS = ("ts", "account_id", "entry_type", "amount_cents", "asset", "strategy_id",
          "order_id", "reverses_entry_id", "reasoning", "host")
INT_FIELDS = ("account_id", "amount_cents", "strategy_id", "order_id", "reverses_entry_id")
TEXT_FIELDS = ("ts", "entry_type", "asset", "reasoning", "host")
REQUIRED = ("ts", "account_id", "entry_type", "amount_cents")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def open_db(path: str) -> sqlite3.Connection:
    """Open the ledger database with foreign keys enforced (SQLite defaults to off)."""
    import postgres_storage
    if postgres_storage.enabled():
        return postgres_storage.connect()
    conn = sqlite3.connect(path, timeout=15.0)
    conn.execute("PRAGMA busy_timeout = 15000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def entry_hash(fields: dict, prev_hash: str) -> str:
    payload = {k: fields.get(k) for k in FIELDS}
    payload["prev_hash"] = prev_hash
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _clean(fields: dict) -> dict:
    """Validate types so the hashed values equal what SQLite will store."""
    unknown = set(fields) - set(FIELDS)
    if unknown:
        raise TypeError(f"unknown entry fields: {sorted(unknown)}")
    clean = {k: fields.get(k) for k in FIELDS}
    if clean["ts"] is None:
        clean["ts"] = utc_now()
    for k in INT_FIELDS:
        v = clean[k]
        if v is None and k not in REQUIRED:
            continue
        if isinstance(v, bool) or not isinstance(v, int):
            raise TypeError(f"{k} must be an int (cents and ids), got {type(v).__name__}: {v!r}")
    for k in TEXT_FIELDS:
        v = clean[k]
        if v is None and k not in REQUIRED:
            continue
        if not isinstance(v, str):
            raise TypeError(f"{k} must be a string, got {type(v).__name__}: {v!r}")
    return clean


def append_entry(conn: sqlite3.Connection, **fields) -> int:
    """Append one entry inside its own transaction so the chain cannot fork."""
    clean = _clean(fields)
    if conn.in_transaction:
        raise RuntimeError("append_entry needs its own transaction: commit or roll back first")
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT hash FROM entries ORDER BY id DESC LIMIT 1").fetchone()
        prev_hash = row[0] if row else GENESIS
        h = entry_hash(clean, prev_hash)
        cols = list(FIELDS) + ["prev_hash", "hash"]
        vals = [clean[k] for k in FIELDS] + [prev_hash, h]
        cur = conn.execute(
            f"INSERT INTO entries ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
        rowid = cur.lastrowid
        conn.commit()
        return rowid
    except BaseException:
        conn.rollback()
        raise


def chain_head(conn: sqlite3.Connection):
    """The hash of the newest entry (None if empty). Store a copy somewhere separate."""
    row = conn.execute("SELECT hash FROM entries ORDER BY id DESC LIMIT 1").fetchone()
    return row[0] if row else None


def verify_chain(conn: sqlite3.Connection, expected_head=None):
    """Return (ok, first_bad_id). Recomputes every hash from the start.

    If expected_head is given, the newest hash must match it too, which catches
    entries deleted from the end of the chain. On a head mismatch the id returned
    is the newest entry's id (None if the table is empty).
    """
    prev = GENESIS
    last_id = None
    cols = ("id",) + FIELDS + ("prev_hash", "hash")
    for row in conn.execute(f"SELECT {','.join(cols)} FROM entries ORDER BY id"):
        d = dict(zip(cols, row))
        if d["prev_hash"] != prev or entry_hash(d, prev) != d["hash"]:
            return False, d["id"]
        prev = d["hash"]
        last_id = d["id"]
    if expected_head is not None and prev != expected_head:
        return False, last_id
    return True, None
