"""Offline regression coverage for the approved direct-PostgreSQL revision.

No live database, real login tokens, snapshots, dumps or restores are used here.
"""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
from types import SimpleNamespace
import sqlite3
import subprocess
import tempfile
import unittest
from unittest import mock

import ledger_chain as lc
import postgres_schema as schema
import postgres_storage as pg
import postgres_transfer
import setup_paper as sp

HERE = Path(__file__).resolve().parent


class Raw:
    """Fake psycopg connection: records statements and tracks transaction state."""
    def __init__(self):
        self.info = SimpleNamespace(transaction_status=0)
        self.calls = []
        self.row = None
        self.rows = []
        self.closed = False

    def execute(self, sql, args=()):
        self.calls.append((sql, args))
        if sql.startswith("BEGIN"):
            self.info.transaction_status = 2
        cursor = mock.MagicMock()
        cursor.fetchone.return_value = self.row
        cursor.fetchall.return_value = self.rows
        cursor.__iter__.return_value = iter(self.rows)
        return cursor

    def cursor(self):
        return mock.MagicMock()

    def commit(self):
        self.calls.append(("COMMIT", ()))
        self.info.transaction_status = 0

    def rollback(self):
        self.calls.append(("ROLLBACK", ()))
        self.info.transaction_status = 0

    def close(self):
        self.closed = True


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"LEDGER_BACKEND": "sqlite"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.raw = Raw()
        self.conn = pg.Connection(self.raw)

    def test_default_preview_is_sqlite_even_with_url(self):
        with mock.patch.dict(os.environ, {"DATABASE_URL": "not-a-real-connection"}):
            conn = lc.open_db(":memory:")
            self.addCleanup(conn.close)
            self.assertIsInstance(conn, sqlite3.Connection)

    def test_postgres_selected_explicitly(self):
        with mock.patch.dict(os.environ, {"LEDGER_BACKEND": "postgres"}), mock.patch.object(pg, "connect") as connect:
            self.assertIs(lc.open_db("ignored.db"), connect.return_value)

    def test_unknown_backend_fails(self):
        with mock.patch.dict(os.environ, {"LEDGER_BACKEND": "postgress"}):
            with self.assertRaises(RuntimeError):
                lc.open_db(":memory:")

    def test_missing_url_no_fallback(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "no SQLite fallback"):
                pg.connect()

    def test_bound_placeholders_and_quoted_question_marks(self):
        query = pg.translate("SELECT '?' AS literal, ? AS bound, '95%' AS pct")
        self.assertEqual(query, "SELECT '?' AS literal, %s AS bound, '95%%' AS pct")

    def test_null_function(self):
        self.assertEqual(pg.translate("SELECT IFNULL(?, '')"), "SELECT COALESCE(%s, '')")

    def test_null_safe_account_instruction_comparison(self):
        self.assertEqual(pg.translate("SELECT kind FROM instructions WHERE account_id IS ?"),
                         "SELECT kind FROM instructions WHERE account_id IS NOT DISTINCT FROM %s")

    def test_ignore(self):
        self.assertEqual(pg.translate("INSERT OR IGNORE INTO instrument_groups VALUES (?,?)"),
                         "INSERT INTO instrument_groups VALUES (%s,%s) ON CONFLICT DO NOTHING")

    def test_replace_supported_mutable_calendar(self):
        query = pg.translate("INSERT OR REPLACE INTO market_closures VALUES (?,?,?)")
        self.assertIn("ON CONFLICT (date_et) DO UPDATE", query)

    def test_replace_unknown_target_refused(self):
        with self.assertRaises(ValueError):
            pg.translate("INSERT OR REPLACE INTO entries VALUES (?)")

    def test_select_does_not_start_write_transaction(self):
        self.conn.execute("SELECT name FROM accounts WHERE id=?", (7,))
        self.assertEqual(self.raw.calls, [("SELECT name FROM accounts WHERE id=%s", (7,))])
        self.assertFalse(self.conn.in_transaction)

    def test_writes_lock_before_insert_and_return_id(self):
        self.raw.row = (21,)
        cursor = self.conn.execute("INSERT INTO instructions (kind) VALUES (?)", ("pause",))
        self.assertEqual(cursor.lastrowid, 21)
        self.assertEqual(self.raw.calls[0][0], "BEGIN")
        self.assertIn("pg_advisory_xact_lock", self.raw.calls[1][0])
        self.assertTrue(self.raw.calls[2][0].endswith("RETURNING id"))
        self.assertTrue(self.conn.in_transaction)

    def test_bool_binding_matches_sqlite_integer_flags(self):
        self.conn.execute("INSERT INTO limits (require_stop) VALUES (?)", (True,))
        self.assertEqual(self.raw.calls[-1][1], (1,))

    def test_begin_immediate_uses_shared_lock(self):
        self.conn.execute("BEGIN IMMEDIATE")
        self.assertEqual(self.raw.calls[1][1], (pg.WRITE_LOCK,))
        with self.assertRaises(RuntimeError):
            self.conn.execute("BEGIN IMMEDIATE")

    def test_append_chain_refuses_nested_transaction(self):
        self.conn.execute("BEGIN IMMEDIATE")
        with self.assertRaisesRegex(RuntimeError, "own transaction"):
            lc.append_entry(self.conn, account_id=1, entry_type="deposit", amount_cents=100)

    def test_every_original_append_only_table_is_guarded(self):
        for table in schema.catalog()[2]:
            for sql in (f"UPDATE {table} SET id=2", f"DELETE FROM {table}"):
                with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                    self.conn.execute(sql)
        self.assertFalse(self.raw.calls)

    def test_ddl_cte_and_multi_statement_refused(self):
        for sql in ("CREATE TABLE x(id INTEGER)", "DROP TABLE accounts", "TRUNCATE entries",
                    "WITH x AS (DELETE FROM entries) SELECT 1", "SELECT 1; DELETE FROM entries"):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                self.conn.execute(sql)
        self.assertFalse(self.raw.calls)

    def test_mutable_tables_remain_editable(self):
        self.conn.execute("UPDATE strategies SET name=? WHERE id=?", ("new name", 1))
        self.assertEqual(self.raw.calls[-1][1], ("new name", 1))

    def test_context_commits_success(self):
        with self.conn:
            self.conn.execute("INSERT INTO alerts (title) VALUES (?)", ("test",))
        self.assertEqual(self.raw.calls[-1][0], "COMMIT")

    def test_context_rolls_back_exception(self):
        with self.assertRaises(ValueError):
            with self.conn:
                self.conn.execute("INSERT INTO alerts (title) VALUES (?)", ("test",))
                raise ValueError("test")
        self.assertEqual(self.raw.calls[-1][0], "ROLLBACK")

    def test_read_only_report_transaction(self):
        self.conn.begin(read_only=True)
        self.assertIn("REPEATABLE READ READ ONLY", self.raw.calls[0][0])
        self.conn.commit()
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()
        self.assertFalse(self.conn.in_transaction)

    def test_init_postgres_only_checks_schema(self):
        with mock.patch.object(lc, "open_db", return_value=self.conn), mock.patch.object(pg, "check_schema") as check:
            self.assertIs(sp.init_db("never-open-this.db"), self.conn)
            check.assert_called_once_with(self.conn)
            self.assertFalse(self.raw.calls)

    def test_failed_schema_check_closes_connection(self):
        with mock.patch.object(lc, "open_db", return_value=self.conn), \
                mock.patch.object(pg, "check_schema", side_effect=RuntimeError("missing")):
            with self.assertRaises(RuntimeError):
                sp.init_db("never-open-this.db")
        self.assertTrue(self.raw.closed)

    def test_missing_schema_fails_clearly(self):
        with self.assertRaisesRegex(RuntimeError, "then Publish"):
            pg.check_schema(self.conn)

    def test_corrupt_pg_chain_blocks_startup(self):
        self.raw.rows = [(name,) for kind, name, _, _ in schema.catalog()[0] if kind in ("table", "view")]
        with mock.patch.object(lc, "verify_chain", return_value=(False, 3)):
            with self.assertRaisesRegex(RuntimeError, "hash-chain"):
                pg.check_schema(self.conn)

    def test_generated_schema_contains_no_snapshots_or_triggers(self):
        ddl = "\n".join(schema.statements())
        self.assertNotIn("CREATE TRIGGER", ddl)
        self.assertNotIn("ledger_snapshots", ddl)
        self.assertNotIn("AUTOINCREMENT", ddl)
        self.assertIn("prev_hash", ddl)
        self.assertIn("LEAST(l.budget_cap_cents", ddl)
        self.assertIn("AS NUMERIC),0) AS INTEGER", ddl)
        self.assertEqual(len(schema.catalog()[1]), 31)

    def test_development_schema_setup_refuses_deployment(self):
        with mock.patch.dict(os.environ, {"REPLIT_DEPLOYMENT": "1"}):
            with self.assertRaisesRegex(RuntimeError, "Publish"):
                schema.apply_development()

    def test_transfer_refuses_production(self):
        with mock.patch.dict(os.environ, {"REPLIT_DEPLOYMENT": "1"}):
            with self.assertRaisesRegex(RuntimeError, "development-only"):
                postgres_transfer.import_development("absent.db", self.conn)

    def test_transfer_missing_file_does_not_create_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "absent.db")
            with mock.patch.dict(os.environ, {"REPLIT_DEPLOYMENT": "0"}):
                with self.assertRaises(sqlite3.OperationalError):
                    postgres_transfer.import_development(path, self.conn)
            self.assertFalse(Path(path).exists())

    def test_transfer_refuses_corruption_before_destination_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "source.db")
            sp.init_db(path).close()
            with mock.patch.object(lc, "verify_chain", return_value=(False, 1)), \
                    mock.patch.dict(os.environ, {"REPLIT_DEPLOYMENT": "0"}):
                with self.assertRaisesRegex(RuntimeError, "invalid"):
                    postgres_transfer.import_development(path, self.conn)
        self.assertFalse(self.raw.calls)

    def test_transfer_refuses_nonempty_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "source.db")
            sp.init_db(path).close()
            self.raw.row = (1,)
            with mock.patch.dict(os.environ, {"REPLIT_DEPLOYMENT": "0"}):
                with self.assertRaisesRegex(RuntimeError, "not empty"):
                    postgres_transfer.import_development(path, self.conn)
            self.assertEqual(self.raw.calls[-1][0], "ROLLBACK")


class StartupTests(unittest.TestCase):
    def test_sync_status_without_database_url_offline(self):
        env = {"PATH": os.environ["PATH"], "LEDGER_BACKEND": "sqlite"}
        result = subprocess.run(["python3", "service.py", "sync-status"], cwd=HERE, env=env,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("DATABASE_URL is unset", result.stdout)

    def test_production_launcher_requires_database_url(self):
        env = {"PATH": os.environ["PATH"]}
        result = subprocess.run(["bash", "start_prod.sh"], cwd=HERE, env=env,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 1)
        self.assertIn("No SQLite fallback", result.stderr)

    def test_wsgi_falls_back_to_session_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(DASH_TOKEN="offline-test-only", SESSION_SECRET="offline-session-only",
                       LEDGER_BACKEND="sqlite", LEDGER_DB=str(Path(tmp) / "test.db"))
            with mock.patch.dict(os.environ, env, clear=True):
                spec = importlib.util.spec_from_file_location("batch7_wsgi", HERE / "wsgi.py")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                self.assertEqual(module.app.secret_key, "offline-session-only")
                self.assertEqual(module.app.test_client().get("/login").status_code, 200)

    def test_pg_backup_button_never_archives_sqlite(self):
        import dashboard
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"LEDGER_BACKEND": "postgres"}):
                app = dashboard.create_app("do-not-open.db", tmp, "none.json",
                                           token="offline-test", secret="offline-session")
                client = app.test_client()
                with client.session_transaction() as session:
                    session.update(ok=True, csrf="test")
                with mock.patch.object(dashboard.bk, "backup_everything") as backup:
                    response = client.post("/backup", data={"csrf": "test"})
                    self.assertEqual(response.status_code, 302)
                    backup.assert_not_called()
                with client.session_transaction() as session:
                    self.assertIn("point-in-time recovery", session["msg"])

    def test_production_launcher_does_not_create_or_restore_schema(self):
        text = (HERE / "start_prod.sh").read_text()
        self.assertNotIn("db-pull", text)
        self.assertNotIn("db-push", text)
        self.assertNotIn("service.py init", text)
        self.assertIn("--workers 1 --threads 4", text)
        self.assertIn('if [[ -n "${BARS_CSV:-}" ]]', text)
        self.assertLess(text.index("storage-status"), text.index("service.py runner"))


if __name__ == "__main__":
    unittest.main()
