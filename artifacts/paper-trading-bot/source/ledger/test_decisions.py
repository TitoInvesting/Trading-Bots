import json
import os
import tempfile
import unittest

import dashboard
import ledger_chain as lc
import setup_paper as sp


class Decisions(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.db = os.path.join(d, "l.db")
        self.conn = sp.init_db(self.db)
        self.addCleanup(self.conn.close)
        self.a = sp.create_paper_account(self.conn, now="2026-10-01T00:00:00Z")
        self.b = sp.create_paper_account(self.conn, name="second", now="2026-10-01T00:00:00Z")
        self.order(self.a, "u1", "approved", None, "breakout entry")
        self.order(self.a, "u2", "refused", ["daily loss limit reached"], "late entry")
        self.order(self.b, "u3", "refused", ["outside trading hours"], "<script>alert(1)</script>")
        self.conn.execute("INSERT INTO log_events (ts, account_id, actor, kind, reasoning) VALUES (?,?,?,?,?)",
                          ("2026-11-20T18:00:00Z", self.a, "trend-mnq", "no_trade", "no breakout this bar"))
        self.conn.commit()
        app = dashboard.create_app(self.db, os.path.join(d, "n"), os.path.join(d, "hb.json"), token="tok", secret="s")
        app.testing = True
        self.c = app.test_client()

    def order(self, acct, uid, decision, refusal, why):
        self.conn.execute(
            "INSERT INTO orders (order_uid, ts, account_id, proposed_by, instrument, side, quantity, risk_cents, reasoning, "
            "decision, refusal_reasons, checks) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (uid, "2026-11-20T18:00:00Z", acct, "trend-mnq", "MNQ", "buy", 2, 5000, why, decision,
             json.dumps(refusal) if refusal else None, "[]"))
        self.conn.commit()

    def login(self):
        self.c.post("/login", data={"token": "tok"})

    def test_needs_login(self):
        self.assertEqual(self.c.get("/decisions").status_code, 302)

    def test_shows_orders_reasons_la_time_and_no_trade_events(self):
        self.login()
        page = self.c.get("/decisions").data.decode()
        for text in ("daily loss limit reached", "outside trading hours", "breakout entry", "no breakout this bar", "Nov 20 10:00"):
            self.assertIn(text, page)

    def test_filters_by_decision_and_account(self):
        self.login()
        page = self.c.get("/decisions?decision=refused").data.decode()
        self.assertIn("daily loss limit reached", page)
        self.assertNotIn("breakout entry", page)
        page = self.c.get(f"/decisions?account={self.b}").data.decode()
        self.assertIn("outside trading hours", page)
        self.assertNotIn("daily loss limit reached", page)
        self.assertNotIn("no breakout this bar", page)           # that skip belongs to the first account
        page = self.c.get("/decisions?decision=approved").data.decode()
        self.assertNotIn("no breakout this bar", page)           # skips are not approvals

    def test_bad_filter_is_refused_and_text_is_escaped(self):
        self.login()
        self.assertEqual(self.c.get("/decisions?decision=whatever").status_code, 400)
        page = self.c.get("/decisions").data.decode()
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)

    def test_home_links_to_it(self):
        self.login()
        self.assertIn('href="/decisions"', self.c.get("/").data.decode())


if __name__ == "__main__":
    unittest.main()
