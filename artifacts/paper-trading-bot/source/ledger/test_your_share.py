import os
import tempfile
import unittest

import dashboard
import ledger_chain as lc
import setup_paper as sp
import your_share as ys


def add(conn, acct, kind, cents):
    lc.append_entry(conn, ts="2026-11-20T18:00:00Z", account_id=acct, entry_type=kind, amount_cents=cents, asset="MNQ", reasoning="t")


class Share(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.db = os.path.join(d, "l.db")
        self.conn = sp.init_db(self.db)
        self.addCleanup(self.conn.close)
        self.paper = sp.create_paper_account(self.conn, now="2026-10-01T00:00:00Z")
        app = dashboard.create_app(self.db, os.path.join(d, "n"), os.path.join(d, "hb.json"), token="tok", secret="s")
        app.testing = True
        self.c = app.test_client()

    def prop(self):
        self.conn.execute("UPDATE accounts SET mode = 'prop_sim' WHERE id = ?", (self.paper,))
        self.conn.commit()

    def test_only_prop_accounts_and_recorded_money(self):
        self.assertEqual(ys.summary(self.conn)["rows"], [])
        self.prop()
        add(self.conn, self.paper, "eval_fee", -13_600)
        add(self.conn, self.paper, "payout", -50_000)
        add(self.conn, self.paper, "realized_pnl", 100_000)
        s = ys.summary(self.conn, 90)
        r = s["rows"][0]
        self.assertEqual((r["paid"], r["fees"], r["net"], r["trading"], r["estimate"]), (50_000, 13_600, 36_400, 100_000, 90_000))
        self.assertEqual(s["total"]["net"], 36_400)

    def test_loss_gives_zero_estimate(self):
        self.prop()
        add(self.conn, self.paper, "realized_pnl", -20_000)
        self.assertEqual(ys.summary(self.conn, 90)["rows"][0]["estimate"], 0)

    def test_page(self):
        self.c.post("/login", data={"token": "tok"})
        self.assertIn("No prop-firm accounts yet", self.c.get("/share").get_data(as_text=True))
        self.prop()
        add(self.conn, self.paper, "payout", -50_000)
        html = self.c.get("/share?split=80").get_data(as_text=True)
        self.assertIn("Paid to you", html)
        self.assertIn("80%", html)
        self.assertIn("Your share", self.c.get("/").get_data(as_text=True))

    def test_bad_split_and_login(self):
        self.assertIn(self.c.get("/share").status_code, (302, 401, 403))
        self.c.post("/login", data={"token": "tok"})
        for bad in ("abc", "150", "-1"):
            self.assertEqual(self.c.get(f"/share?split={bad}").status_code, 400)


if __name__ == "__main__":
    unittest.main()
