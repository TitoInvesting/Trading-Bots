import unittest
from datetime import datetime, timezone

import audit
import improvement_notes as notes
import setup_paper as sp

NOW = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)
T = "2026-11-16T10:00:00Z"


class Audit(unittest.TestCase):
    def setUp(self):
        self.conn = sp.init_db(":memory:")
        self.acct = sp.create_paper_account(self.conn, now=T)

    def log_errors(self, n):
        for i in range(n):
            self.conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning) VALUES (?,?,?,?)",
                              ("2026-11-17T09:00:00Z", "trend-mnq", "error", "boom"))
        self.conn.commit()

    def titles(self):
        return [f["title"] for f in audit.find_issues(self.conn, now=NOW, last_backup_ts="2026-11-17T08:00:00Z")]

    def test_quiet_system_has_no_issues(self):
        self.assertEqual(self.titles(), [])

    def test_repeated_errors_found(self):
        self.log_errors(6)
        self.assertIn("trend-mnq: repeated errors", self.titles())

    def test_few_errors_ignored(self):
        self.log_errors(2)
        self.assertEqual(self.titles(), [])

    def test_missing_or_old_backup_found(self):
        self.assertIn("No backup in the last 24 hours",
                      [f["title"] for f in audit.find_issues(self.conn, now=NOW, last_backup_ts=None)])
        self.assertIn("No backup in the last 24 hours",
                      [f["title"] for f in audit.find_issues(self.conn, now=NOW, last_backup_ts="2026-11-10T00:00:00Z")])

    def test_run_writes_once_not_every_day(self):
        self.log_errors(6)
        first = audit.run_audit(self.conn, now=NOW, last_backup_ts="2026-11-17T08:00:00Z")
        second = audit.run_audit(self.conn, now=NOW, last_backup_ts="2026-11-17T08:00:00Z")
        self.assertEqual(len(first), 1)
        self.assertEqual(second, [])
        self.assertEqual(notes.list_notes(self.conn)[0]["source"], "audit")
        # after Tito closes it and the problem persists, it can be raised again
        notes.set_status(self.conn, first[0], "done")
        self.assertEqual(len(audit.run_audit(self.conn, now=NOW, last_backup_ts="2026-11-17T08:00:00Z")), 1)

    def test_refusal_rate_found(self):
        sid = self.conn.execute("SELECT id FROM accounts").fetchone()[0]
        for i in range(12):
            self.conn.execute(
                "INSERT INTO orders (order_uid, ts, account_id, proposed_by, instrument, side, quantity, decision, "
                "refusal_reasons, checks) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (f"u{i}", T, sid, "trend-mnq", "MNQ", "buy", 1, "refused", '["daily loss limit"]', "{}"))
        self.conn.commit()
        self.assertIn("trend-mnq: most orders refused by the breaker", self.titles())


if __name__ == "__main__":
    unittest.main()
