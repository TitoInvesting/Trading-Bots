"""Tests for the app layer (2026-11-16): paper broker, bot, runner, heartbeat, dashboard.
Run: python3 -m unittest test_app   (synthetic bars only; nothing here is market data)"""
import json
import os
import tempfile
import unittest

import alerts as al
import bots
import dashboard
import ledger_chain as lc
import market_data as md
import paper_broker as pb
import runner as rn
import setup_paper as sp


def trending_bars(n=120):
    """Flat, then a steady climb, then a sharp drop: guarantees one breakout entry and a later stop/exit."""
    bars, price, t = [], 20000.0, 0
    from datetime import datetime, timedelta
    ts = datetime(2026, 11, 2, 14, 30)
    for i in range(n):
        if i < 40:
            c = price + (1 if i % 2 else -1) * 2
        elif i < 80:
            c = price + 12
        else:
            c = price - 600
        bars.append(dict(ts=(ts + timedelta(minutes=5 * i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                         o=price, h=max(price, c) + 3, l=min(price, c) - 3, c=c))
        price = c
    return bars


def resume(conn, acct=None):
    conn.execute("INSERT INTO instructions (ts, account_id, kind, payload, issued_by) VALUES (?,?,?,?,?)",
                 (lc.utc_now(), acct, "resume", "{}", "user"))
    conn.commit()


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.db = os.path.join(self.dir, "l.db")
        self.conn = sp.init_db(self.db)
        self.addCleanup(self.conn.close)
        self.acct = sp.create_paper_account(self.conn, risk_per_trade_pct=1.0, daily_loss_pct=50.0, max_drawdown_pct=50.0)
        self.hb = os.path.join(self.dir, "hb.json")

    def make_runner(self, bars=None):
        feed = md.ReplayFeed({"MNQ": bars or trending_bars()})
        return rn.Runner(self.conn, feed, [(self.acct, [bots.TrendBot("trend", "MNQ", channel=10, exit_channel=5, atr_n=5)])],
                         notes_dir=os.path.join(os.path.dirname(os.path.abspath(__file__)), "research_notes"),
                         heartbeat_path=self.hb)


class PaperBroker(unittest.TestCase):
    def test_average_cost_and_realized_points(self):
        net, avg, r = pb._apply(0.0, 0.0, 2, 100.0)
        self.assertEqual((net, avg, r), (2, 100.0, 0.0))
        net, avg, r = pb._apply(net, avg, 2, 110.0)
        self.assertEqual((net, avg), (4, 105.0))
        net, avg, r = pb._apply(net, avg, -1, 115.0)
        self.assertEqual((net, avg, r), (3, 105.0, 10.0))
        net, avg, r = pb._apply(net, avg, -5, 100.0)         # closes 3, flips short 2
        self.assertEqual((net, avg, r), (-2, 100.0, -15.0))

    def test_fill_realizes_pnl_in_cents_and_is_idempotent(self):
        d = tempfile.mkdtemp()
        conn = sp.init_db(os.path.join(d, "l.db"))
        acct = sp.create_paper_account(conn)
        import circuit_breaker as cb
        resume(conn)
        o1 = cb.evaluate(conn, dict(order_uid="a", account_id=acct, proposed_by="t", instrument="MNQ", side="buy", quantity=2,
                                    entry_price=100.0, stop_price=90.0, margin_per_unit_cents=50000, risk_cents=100), now=lc.utc_now())
        pb.execute(conn, o1["order_id"], 100.0, lc.utc_now())
        o2 = cb.evaluate(conn, dict(order_uid="b", account_id=acct, proposed_by="t", instrument="MNQ", side="sell", quantity=1,
                                    entry_price=110.0, stop_price=None, margin_per_unit_cents=0, risk_cents=0), now=lc.utc_now())
        fill = pb.execute(conn, o2["order_id"], 110.0, lc.utc_now())
        self.assertEqual(fill["realized_cents"], 2000)                       # 10 points x $2 x 1 contract
        self.assertIsNone(pb.execute(conn, o2["order_id"], 110.0, lc.utc_now()))   # already filled
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM fills").fetchone()[0], 2)
        self.assertTrue(lc.verify_chain(conn)[0])


class RunnerTests(Base):
    def test_starts_paused_and_places_nothing(self):
        r = self.make_runner()
        r.startup()
        for _ in range(120):
            r.cycle()
        self.assertTrue(r.paused())
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 0)

    def test_restart_pauses_again_even_after_resume(self):
        r = self.make_runner()
        r.startup()
        resume(self.conn)
        self.assertFalse(r.paused())
        r.startup()
        self.assertTrue(r.paused())

    def test_resumed_bot_trades_through_breaker_and_logs_notes(self):
        r = self.make_runner()
        r.startup()
        resume(self.conn)
        for _ in range(120):
            r.cycle()
        self.assertIsNone(r.last_error)
        approved = self.conn.execute("SELECT COUNT(*) FROM orders WHERE decision = 'approved'").fetchone()[0]
        self.assertGreaterEqual(approved, 2)                                  # an entry and an exit
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM fills").fetchone()[0], approved)
        self.assertGreater(self.conn.execute("SELECT COUNT(*) FROM note_uses").fetchone()[0], 0)
        self.assertGreaterEqual(self.conn.execute(
            "SELECT COUNT(*) FROM entries WHERE entry_type = 'realized_pnl'").fetchone()[0], 1)
        self.assertTrue(lc.verify_chain(self.conn)[0])

    def test_stop_fill_books_a_loss(self):
        bars = trending_bars()
        r = self.make_runner(bars)
        r.startup()
        resume(self.conn)
        for _ in range(120):
            r.cycle()
        stops = self.conn.execute("SELECT COUNT(*) FROM orders WHERE proposed_by = 'paper-broker' "
                                  "AND decision = 'approved'").fetchone()[0]
        self.assertGreaterEqual(stops, 1)                                     # the drop hit the long's stop
        loss = self.conn.execute("SELECT amount_cents FROM entries e JOIN orders o ON o.id = e.order_id "
                                 "WHERE e.entry_type = 'realized_pnl' AND o.proposed_by = 'paper-broker' "
                                 "ORDER BY e.id LIMIT 1").fetchone()
        self.assertIsNotNone(loss)

    def test_rerunning_the_same_bar_cannot_double_fill(self):
        r = self.make_runner()
        r.startup()
        resume(self.conn)
        for _ in range(60):
            r.cycle()
        before = self.conn.execute("SELECT COUNT(*) FROM fills").fetchone()[0]
        bot = r.assignments[0][1][0]
        p = bot.propose(self.conn, self.acct, r.feed, None)
        if p is not None:                                                     # same bar proposed again
            import circuit_breaker as cb
            res = cb.evaluate(self.conn, p, now=r.feed.now_ts())
            self.assertEqual(res["decision"], "refused")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM fills").fetchone()[0], before)

    def test_watchdog_pauses_account_on_open_loss(self):
        r = self.make_runner()
        r.startup()
        resume(self.conn)
        import watchdog as wd
        res = wd.check_open_loss(self.conn, self.acct, -10_000_000, lc.utc_now())   # a huge open loss
        self.assertTrue(res["breached"])

    def test_a_failing_cycle_is_logged_and_alerted_not_raised(self):
        r = self.make_runner()
        r.startup()
        r.feed.advance = lambda: (_ for _ in ()).throw(RuntimeError("feed down"))
        rep = r.cycle()
        self.assertIn("feed down", rep["error"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM alerts WHERE source = 'runner'").fetchone()[0], 1)

    def test_heartbeat_written_and_stale_detection(self):
        r = self.make_runner()
        r.startup()
        r.cycle()
        with open(self.hb) as f:
            beat = json.load(f)
        self.assertEqual(beat["cycles"], 1)
        ok, _ = rn.check_heartbeat(self.conn, self.hb, max_age_seconds=60)
        self.assertTrue(ok)
        ok, age = rn.check_heartbeat(self.conn, self.hb, max_age_seconds=60, now="2099-01-01T00:00:00Z")
        self.assertFalse(ok)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM alerts WHERE source = 'heartbeat'").fetchone()[0], 1)
        ok, _ = rn.check_heartbeat(self.conn, os.path.join(self.dir, "missing.json"))
        self.assertFalse(ok)


class DashboardTests(Base):
    def setUp(self):
        super().setUp()
        self.notes = os.path.join(os.path.dirname(os.path.abspath(__file__)), "research_notes")
        app = dashboard.create_app(self.db, self.notes, self.hb, token="tok", secret="s3cret")
        app.testing = True
        self.c = app.test_client()

    def login(self):
        self.c.post("/login", data={"token": "tok"})
        with self.c.session_transaction() as s:
            return s["csrf"]

    def test_requires_login_and_rejects_bad_token(self):
        self.assertEqual(self.c.get("/").status_code, 302)
        self.assertEqual(self.c.post("/login", data={"token": "wrong"}).status_code, 403)
        self.login()
        self.assertEqual(self.c.get("/").status_code, 200)

    def test_refuses_to_start_without_secrets(self):
        for k in ("DASH_TOKEN", "DASH_SECRET"):
            os.environ.pop(k, None)
        with self.assertRaises(RuntimeError):
            dashboard.create_app(self.db, self.notes, self.hb)

    def test_pause_resume_need_csrf_and_write_instructions(self):
        csrf = self.login()
        self.assertEqual(self.c.post("/control", data={"scope": "system", "action": "pause", "csrf": "bad"}).status_code, 400)
        self.c.post("/control", data={"scope": "system", "action": "pause", "csrf": csrf})
        self.c.post("/control", data={"scope": str(self.acct), "action": "resume", "csrf": csrf})
        kinds = [r[0] for r in self.conn.execute("SELECT kind FROM instructions ORDER BY id")]
        self.assertEqual(kinds, ["pause", "resume"])
        self.assertEqual(self.c.post("/control", data={"scope": "system", "action": "go_ahead", "csrf": csrf}).status_code, 400)

    def test_note_status_only_for_known_notes_and_is_tito(self):
        csrf = self.login()
        self.assertEqual(self.c.post("/notes/not-a-note", data={"status": "supported", "csrf": csrf}).status_code, 404)
        self.c.post("/notes/douglas-zone", data={"status": "supported", "csrf": csrf})
        row = self.conn.execute("SELECT status, set_by FROM note_status ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(row, ("supported", "tito"))

    def test_status_api_and_page_show_state(self):
        self.login()
        r = self.c.get("/api/status").get_json()
        self.assertIn("paused", r)
        self.assertIn(b"futures-paper", self.c.get("/").data)

    def _app_with(self, code_dir=None, backup_dir=None):
        app = dashboard.create_app(self.db, self.notes, self.hb, token="tok", secret="s3cret",
                                   backup_dir=backup_dir, code_dir=code_dir)
        app.testing = True
        return app.test_client()

    def test_backup_button_saves_checked_copy_without_secrets(self):
        import tarfile
        code, out = tempfile.mkdtemp(), os.path.join(tempfile.mkdtemp(), "bk")
        with open(os.path.join(code, "app.py"), "w") as f:
            f.write("print('hi')")
        with open(os.path.join(code, ".env"), "w") as f:
            f.write("KEY=abc")
        c = self._app_with(code, out)
        c.post("/login", data={"token": "tok"})
        with c.session_transaction() as s:
            csrf = s["csrf"]
        self.assertEqual(c.post("/backup", data={"csrf": "bad"}).status_code, 400)
        c.post("/backup", data={"csrf": csrf})
        bundles = [x for x in os.listdir(out) if x.endswith(".tar.gz")]
        self.assertEqual(len(bundles), 1)
        with tarfile.open(os.path.join(out, bundles[0])) as tar:
            names = tar.getnames()
        self.assertIn("db/ledger.db", names)
        self.assertFalse(any(n.endswith(".env") for n in names))
        self.assertIn(b"Last copy", c.get("/").data)
        self.assertTrue(self.conn.execute("SELECT 1 FROM log_events WHERE reasoning LIKE 'backup saved%'").fetchone())

    def test_banner_says_paper_until_a_live_account_exists(self):
        self.login()
        self.assertIn(b"No real money is moving", self.c.get("/").data)
        self.conn.execute("INSERT INTO accounts (name, market, platform, mode, created_ts) VALUES ('live-x', 'futures', 'p', 'live', '2026-11-19T00:00:00Z')")
        self.conn.commit()
        page = self.c.get("/").data
        self.assertIn(b"Real money can move on: live-x", page)
        self.assertNotIn(b"No real money is moving", page)

    def test_spending_card_saves_plan_and_costs_and_warns(self):
        csrf = self.login()
        self.assertEqual(self.c.post("/spend/plan", data={"csrf": "bad", "budget": "100", "stop": "2027-06-30"}).status_code, 400)
        self.assertIn(b"No spending plan set yet", self.c.get("/").data)
        page = self.c.post("/spend/plan", data={"csrf": csrf, "budget": "1,000", "stop": "2027-06-30"}, follow_redirects=True).data
        self.assertIn(b"Spending plan saved", page)
        self.c.post("/spend/cost", data={"csrf": csrf, "amount": "850.50", "what": "Replit", "category": "hosting"})
        page = self.c.get("/").data
        self.assertIn(b"WARNING", page)
        self.assertIn(b"$850.50", page)
        bad = self.c.post("/spend/cost", data={"csrf": csrf, "amount": "-5", "what": "x", "category": "other"}, follow_redirects=True).data
        self.assertIn(b"Not saved", bad)
        bad = self.c.post("/spend/plan", data={"csrf": csrf, "budget": "abc", "stop": "2027-06-30"}, follow_redirects=True).data
        self.assertIn(b"Not saved", bad)

    def test_expansion_button_shows_not_yet_with_reasons(self):
        csrf = self.login()
        self.assertEqual(self.c.post("/expansion", data={"csrf": "bad", "firm": "Lucid"}).status_code, 400)
        self.assertEqual(self.c.post("/expansion", data={"csrf": csrf, "firm": ""}).status_code, 400)
        page = self.c.post("/expansion", data={"csrf": csrf, "firm": "Lucid"}, follow_redirects=True).data
        self.assertIn(b"NOT YET", page)
        self.assertIn(b"Lucid rules are missing", page)
        self.assertNotIn(b"NOT YET", self.c.get("/").data)   # shown once, then cleared

    def test_improvement_notes_write_export_and_close(self):
        import improvement_notes as imp
        csrf = self.login()
        bad = self.c.post("/improve/new", data={"csrf": csrf, "area": "nope", "severity": "info", "title": "t", "what_happened": "w"})
        self.assertEqual(bad.status_code, 302)
        self.assertEqual(imp.open_count(self.conn), 0)                              # invalid area refused
        self.c.post("/improve/new", data={"csrf": csrf, "area": "strategy", "severity": "attention",
                                          "title": "Trend bot skips most signals",
                                          "what_happened": "api_key=AIzaSyFAKEFAKEFAKEFAKEFAKEFAKE12345 appeared in a log",
                                          "suggested_change": "Review sizing"})
        self.assertEqual(imp.open_count(self.conn), 1)
        nid = imp.list_notes(self.conn)[0]["id"]
        self.assertIn(b"Trend bot skips most signals", self.c.get("/").data)
        self.assertEqual(self.c.post(f"/improve/{nid}/export", data={"csrf": "bad"}).status_code, 400)
        r = self.c.post(f"/improve/{nid}/export", data={"csrf": csrf})
        self.assertIn(b"IMPROVEMENT NOTE FOR CLAUDE", r.data)
        self.assertNotIn(b"AIzaSy", r.data)                                          # secrets scrubbed
        self.assertEqual(imp.list_notes(self.conn, "sent_to_claude")[0]["id"], nid)
        self.c.post(f"/improve/{nid}/status", data={"csrf": csrf, "status": "done"})
        self.assertEqual(imp.list_notes(self.conn, "done")[0]["id"], nid)
        self.assertEqual(self.c.post(f"/improve/{nid}/status", data={"csrf": csrf, "status": "bogus"}).status_code, 400)
        self.assertEqual(self.c.post("/improve/9999/export", data={"csrf": csrf}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
