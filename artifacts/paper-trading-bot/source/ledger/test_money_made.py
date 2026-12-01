import os
import tempfile
import unittest
from datetime import datetime, timezone

import dashboard
import ledger_chain as lc
import money_made as mm
import setup_paper as sp

NOW = datetime(2026, 11, 20, 20, 0, tzinfo=timezone.utc)      # 12:00 noon in Los Angeles on Fri Nov 20


def add(conn, acct, ts, kind, cents, asset="MNQ"):
    lc.append_entry(conn, ts=ts, account_id=acct, entry_type=kind, amount_cents=cents, asset=asset, reasoning="t")


class Periods(unittest.TestCase):
    def setUp(self):
        self.conn = sp.init_db(":memory:")
        self.a = sp.create_paper_account(self.conn, now="2026-10-01T00:00:00Z")

    def test_periods_use_the_los_angeles_day(self):
        add(self.conn, self.a, "2026-11-20T18:00:00Z", "realized_pnl", 1000)    # today 10:00 LA
        add(self.conn, self.a, "2026-11-20T07:30:00Z", "realized_pnl", 200)     # Nov 19 23:30 LA: yesterday, not today
        add(self.conn, self.a, "2026-11-14T20:00:00Z", "realized_pnl", 50)      # 6 days back: inside the 7 days
        add(self.conn, self.a, "2026-11-13T20:00:00Z", "realized_pnl", 7)       # 7 days back: outside, still this month
        add(self.conn, self.a, "2026-10-30T20:00:00Z", "realized_pnl", 3)       # last month: all time only
        t = mm.summary(self.conn, [self.a], now=NOW)["totals"]
        self.assertEqual(t, dict(today=1000, week=1250, month=1257, all=1260))

    def test_fees_and_funding_count_but_deposits_payouts_and_eval_fees_do_not(self):
        add(self.conn, self.a, "2026-11-20T18:00:00Z", "realized_pnl", 1000)
        add(self.conn, self.a, "2026-11-20T18:00:00Z", "fee", -150)
        add(self.conn, self.a, "2026-11-20T18:00:00Z", "funding", -10)
        for kind, c in (("deposit", 5_000_000), ("payout", -40_000), ("eval_fee", -13_600), ("withdrawal", -100)):
            add(self.conn, self.a, "2026-11-20T18:00:00Z", kind, c)
        self.assertEqual(mm.summary(self.conn, [self.a], now=NOW)["totals"]["all"], 840)

    def test_by_instrument_best_and_worst(self):
        add(self.conn, self.a, "2026-11-20T18:00:00Z", "realized_pnl", 900, "MNQ")
        add(self.conn, self.a, "2026-11-20T18:00:00Z", "realized_pnl", -400, "MGC")
        add(self.conn, self.a, "2026-11-20T18:00:00Z", "realized_pnl", 100, "MES")
        r = mm.summary(self.conn, [self.a], now=NOW)
        self.assertEqual([x["instrument"] for x in r["by_instrument"]], ["MNQ", "MES", "MGC"])
        self.assertEqual((r["best"], r["worst"]), ("MNQ", "MGC"))

    def test_no_best_or_worst_with_one_instrument_and_empty_is_zero(self):
        add(self.conn, self.a, "2026-11-20T18:00:00Z", "realized_pnl", 900)
        r = mm.summary(self.conn, [self.a], now=NOW)
        self.assertEqual((r["best"], r["worst"]), (None, None))
        e = mm.summary(self.conn, [], now=NOW)
        self.assertEqual((e["totals"]["all"], e["by_instrument"]), (0, []))

    def test_only_the_asked_accounts_are_counted(self):
        b = sp.create_paper_account(self.conn, name="other", now="2026-10-01T00:00:00Z")
        add(self.conn, self.a, "2026-11-20T18:00:00Z", "realized_pnl", 500)
        add(self.conn, b, "2026-11-20T18:00:00Z", "realized_pnl", 700)
        self.assertEqual(mm.summary(self.conn, [self.a], now=NOW)["totals"]["all"], 500)
        self.assertEqual(mm.summary(self.conn, [self.a, b], now=NOW)["totals"]["all"], 1200)


class Pages(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.db = os.path.join(d, "l.db")
        self.conn = sp.init_db(self.db)
        self.addCleanup(self.conn.close)
        self.a = sp.create_paper_account(self.conn, now="2026-10-01T00:00:00Z")
        app = dashboard.create_app(self.db, os.path.join(d, "notes"), os.path.join(d, "hb.json"), token="tok", secret="s3cret")
        app.testing = True
        self.c = app.test_client()

    def login(self):
        self.c.post("/login", data={"token": "tok"})

    def test_account_page_needs_login_and_404s_unknown(self):
        self.assertEqual(self.c.get(f"/account/{self.a}").status_code, 302)
        self.login()
        self.assertEqual(self.c.get("/account/9999").status_code, 404)

    def test_account_page_shows_money_made_by_instrument(self):
        add(self.conn, self.a, lc.utc_now(), "realized_pnl", 12345, "MNQ")
        add(self.conn, self.a, lc.utc_now(), "realized_pnl", -2000, "MGC")
        self.login()
        page = self.c.get(f"/account/{self.a}").data.decode()
        self.assertIn("Money made", page)
        self.assertIn("+$123.45", page)
        self.assertIn("-$20.00", page)
        self.assertIn(">best<", page)
        self.assertIn(">worst<", page)

    def test_home_shows_totals_by_kind_and_never_mixes_live_with_paper(self):
        add(self.conn, self.a, lc.utc_now(), "realized_pnl", 5000, "MNQ")
        self.conn.execute("INSERT INTO accounts (name, market, platform, mode, created_ts) VALUES ('live-x', 'futures', 'p', 'live', '2026-11-19T00:00:00Z')")
        self.conn.commit()
        live = self.conn.execute("SELECT id FROM accounts WHERE name = 'live-x'").fetchone()[0]
        add(self.conn, live, lc.utc_now(), "realized_pnl", 700, "MNQ")
        self.login()
        page = self.c.get("/").data.decode()
        self.assertIn("Practice (paper)", page)
        self.assertIn("+$50.00", page)
        self.assertIn(">Live<", page)
        self.assertIn("+$7.00", page)
        self.assertNotIn("+$57.00", page)
        self.assertIn(f'href="/account/{self.a}"', page)


if __name__ == "__main__":
    unittest.main()
