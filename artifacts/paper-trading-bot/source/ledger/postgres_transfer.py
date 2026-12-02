"""Explicit one-time SQLite -> DEVELOPMENT PostgreSQL data transfer.

Not called by startup or deployment. Never removes/changes the SQLite source.
The destination must already have its schema and contain no ledger data.
"""
import contextlib
import os
import sqlite3
import urllib.parse

import ledger_chain as lc
from postgres_schema import catalog


def import_development(source_path, destination):
    """Preserve IDs, rows and hashes atomically, then advance sequence IDs.

    Caller must confirm DATABASE_URL is the managed DEVELOPMENT connection.
    Production schema and data are not migrated by this utility.
    """
    if os.environ.get("REPLIT_DEPLOYMENT") == "1":
        raise RuntimeError("This transfer is development-only, not a production startup operation")
    if getattr(destination, "backend", None) != "postgres":
        raise ValueError("destination must be the confirmed development PostgreSQL connection")
    if destination.in_transaction:
        raise ValueError("destination must not have pending work")
    uri = "file:" + urllib.parse.quote(os.path.abspath(source_path), safe="/") + "?mode=ro"
    tables = catalog()[1]
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as source:
        source.execute("BEGIN")  # consistent read; never copies raw WAL bytes
        if not lc.verify_chain(source)[0]:
            raise RuntimeError("SQLite chain is invalid; nothing imported")
        head = lc.chain_head(source)
        destination.begin()
        try:
            # All app writers hold this same transaction lock.
            for name in tables:
                if destination.execute(f"SELECT 1 FROM {name} LIMIT 1").fetchone():
                    raise RuntimeError("Destination is not empty; refusing to merge or overwrite")
            counts = {}
            for name, info in tables.items():
                columns = ",".join(info["columns"])
                placeholders = ",".join("?" for _ in info["columns"])
                counts[name] = 0
                for row in source.execute(f"SELECT {columns} FROM {name} ORDER BY rowid"):
                    destination.execute(f"INSERT INTO {name} ({columns}) VALUES ({placeholders})", row)
                    counts[name] += 1
                if info["serial"]:
                    # Names come exclusively from the trusted schema, never request input.
                    destination.execute(
                        f"SELECT setval(pg_get_serial_sequence('{name}','id'), "
                        f"COALESCE((SELECT MAX(id) FROM {name}),1), "
                        f"EXISTS(SELECT 1 FROM {name}))")
            if not lc.verify_chain(destination, expected_head=head)[0] or lc.chain_head(destination) != head:
                raise RuntimeError("Transferred ledger did not retain its exact chain head")
            destination.commit()
            return dict(imported=True, chain_head=head, rows=sum(counts.values()), counts=counts)
        except BaseException:
            destination.rollback()
            raise
