"""Regression coverage for watchdog isolation, paper exits, accounting and dashboard safety."""
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import audit
import bots
import circuit_breaker as cb
import dashboard
import knowledge
import ledger_chain as lc
import lucid_rules as lr
import market_data as md
import paper_broker as pb
import runner
import setup_paper as sp
import spend
import your_share

HERE = os.path.dirname(os.path.abspath(__file__))
NOTES = os.path.join(HERE, "research_notes")
T = "2026-11-10T15:00:00Z"
EARLIER = "2026-11-01T00:00:00Z"


class LedgerFixes(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = os.path.join(self.temp.name, "ledger.db")
        self.conn = sp.init_db(self.path)
        self.addCleanup(self.conn.close)
        self.acct = sp.create_paper_account(self.conn, now=EARLIER)

    def append(self, kind, cents):
        return lc.append_entry(self.conn, ts=T, account_id=self.acct,
                               entry_type=kind, amount_cents=cents, reasoning="regression fixture")

    def balance(self):
        return self.conn.execute("SELECT balance_cents FROM account_balance WHERE account_id=?",
                                 (self.acct,)).fetchone()[0]

    def make_lucid(self):
        acct = lr.add_lucid_account(self.conn, name="lucid-regression", size_dollars=50_000,
                                    instrument_caps={"MNQ": 40}, rules_checked_on="2026-11-01",
                                    now=EARLIER)
        self.conn.execute("INSERT INTO instructions (ts, account_id, kind, payload, issued_by) "
                          "VALUES (?,?,'go_ahead','{}','user')", (EARLIER, acct))
        self.conn.commit()
        lr.load_news_events(self.conn, [], source="test", range_from="2026-11-09T00:00:00Z",
                            range_to="2026-11-12T00:00:00Z", now=T)
        lr.record_mark(self.conn, acct, 0, T)
        return acct

    def open_position(self, acct, side="buy"):
        proposal = dict(order_uid=f"open-{acct}-{side}", account_id=acct, proposed_by="test",
                        instrument="MNQ", side=side, quantity=1, entry_price=20000,
                        stop_price=19000 if side == "buy" else 21000, leverage=None,
                        margin_per_unit_cents=50_000, risk_cents=1_000, reasoning="fixture")
        res = cb.evaluate(self.conn, proposal, now=T)
        self.assertEqual(res["decision"], "approved", res["reasons"])
        pb.execute(self.conn, res["order_id"], 20000, T)

    def run_bar(self, acct, price=20000):
        bar = dict(ts=T, o=price, h=price, l=price, c=price)
        bot = Mock()
        bot.propose.return_value = None
        r = runner.Runner(self.conn, md.ReplayFeed({"MNQ": [bar]}),
                          [(acct, [bot]), (self.acct, [])],
                          heartbeat_path=os.path.join(self.temp.name, "heartbeat.json"))
        return r.cycle(), bot

    def test_pause_reason_is_account_local_and_equity_is_marked_once(self):
        acct = self.make_lucid()
        # A prior open-profit peak raises Lucid's trailing line without a realized loss.
        # Returning to the starting equity breaches that line, not the generic loss check.
        lr.record_mark(self.conn, acct, 170_000, T)
        before = self.conn.execute("SELECT COUNT(*) FROM equity_marks WHERE account_id=?", (acct,)).fetchone()[0]
        report, bot = self.run_bar(acct)
        self.assertNotIn("error", report)
        titles = [r[0] for r in self.conn.execute("SELECT title FROM alerts WHERE source='watchdog'")]
        self.assertTrue(any("max_loss_cushion_reached" in t for t in titles), titles)
        self.assertFalse(any("None" in t or f"Account {self.acct} paused" in t for t in titles), titles)
        key = self.conn.execute("SELECT dedupe_key FROM alerts WHERE title LIKE '%paused:%'").fetchone()[0]
        self.assertIn("max_loss_cushion_reached", key)
        after = self.conn.execute("SELECT COUNT(*) FROM equity_marks WHERE account_id=?", (acct,)).fetchone()[0]
        self.assertEqual(after - before, 1)
        self.assertEqual(len(report["watchdog"]), 3)
        bot.propose.assert_not_called()

    def test_lucid_flatten_uses_breaker_and_prevents_new_entries(self):
        acct = self.make_lucid()
        self.open_position(acct)
        with patch.object(pb.cb, "evaluate", wraps=cb.evaluate) as evaluate:
            report, bot = self.run_bar(acct, price=19150)
        self.assertNotIn("error", report)
        self.assertEqual(pb.position_state(self.conn, acct, "MNQ")[0], 0)
        self.assertEqual(len(report["flattens"]), 1)
        closing = evaluate.call_args.args[1]
        self.assertEqual((closing["proposed_by"], closing["side"], closing["risk_cents"]),
                         ("watchdog", "sell", 0))
        self.assertTrue(closing["order_uid"].startswith(f"flatten-{acct}-MNQ-"))
        bot.propose.assert_not_called()

    def test_manual_pause_blocks_flatten_and_raises_urgent_alert(self):
        acct = self.make_lucid()
        self.open_position(acct)
        self.conn.execute("INSERT INTO instructions (ts, account_id, kind, payload, issued_by) "
                          "VALUES (?,?,'pause','{}','user')", (T, acct))
        self.conn.commit()
        report, bot = self.run_bar(acct, price=19150)
        self.assertNotIn("error", report)
        self.assertEqual(pb.position_state(self.conn, acct, "MNQ")[0], 1)
        self.assertIn("paused_account", report["flattens"][0]["refused"])
        alert = self.conn.execute("SELECT severity, title, detail FROM alerts WHERE dedupe_key=?",
                                  (f"flatten-fail-{acct}-MNQ",)).fetchone()
        self.assertEqual(alert[0], "urgent")
        self.assertIn("could NOT flatten MNQ", alert[1])
        self.assertIn("paused_account", alert[2])
        bot.propose.assert_not_called()

    def test_flatten_without_a_price_reports_refusal(self):
        self.open_position(self.acct)
        self.assertEqual(pb.flatten_all(self.conn, self.acct, {}, T),
                         [{"instrument": "MNQ", "refused": ["no_bar_price"]}])
        self.assertEqual(pb.position_state(self.conn, self.acct, "MNQ")[0], 1)

    def test_flatten_closes_short_and_repeated_call_is_empty(self):
        self.open_position(self.acct, side="sell")
        bar = dict(ts=T, o=20000, h=20000, l=20000, c=20000)
        result = pb.flatten_all(self.conn, self.acct, {"MNQ": bar}, T)
        self.assertIn("fill", result[0])
        self.assertEqual(pb.position_state(self.conn, self.acct, "MNQ")[0], 0)
        self.assertEqual(pb.flatten_all(self.conn, self.acct, {"MNQ": bar}, T), [])

    def breakout_feed(self):
        bars = [dict(ts=f"2026-11-10T14:{n:02}:00Z", o=100, h=100, l=100, c=100) for n in range(25)]
        bars[-1] = dict(ts=T, o=100, h=110, l=100, c=110)
        feed = md.ReplayFeed({"MNQ": bars})
        feed.pos = len(bars) - 1
        return feed

    def test_audit_catches_one_contract_risk_skips_from_trend_bot(self):
        bot = bots.TrendBot("too-large", "MNQ")
        with patch.object(bots, "_atr", return_value=100_000):
            for _ in range(20):
                self.assertIsNone(bot.propose(self.conn, self.acct, self.breakout_feed()))
        issues = audit.find_issues(self.conn, now=datetime(2026, 11, 10, 16, tzinfo=timezone.utc))
        self.assertTrue(any(i["title"] == "too-large: sized to zero contracts most of the time" for i in issues))

    def test_zero_atr_signal_logs_no_trade_instead_of_invalid_stop(self):
        # A literal flat series has no breakout; force a zero ATR on a signal to exercise the guard.
        with patch.object(bots, "_atr", return_value=0):
            self.assertIsNone(bots.TrendBot("flat", "MNQ").propose(self.conn, self.acct, self.breakout_feed()))
        kind, reason = self.conn.execute("SELECT kind, reasoning FROM log_events WHERE actor='flat'").fetchone()
        self.assertEqual(kind, "no_trade")
        self.assertIn("ATR is 0", reason)
        self.assertIn("no valid stop", reason)

    def test_flat_bars_return_none_without_crashing(self):
        feed = self.breakout_feed()
        feed.bars["MNQ"][-1].update(o=100, h=100, l=100, c=100)
        self.assertIsNone(bots.TrendBot("flat", "MNQ").propose(self.conn, self.acct, feed))

    def test_sqlite_busy_timeout_is_at_least_fifteen_seconds(self):
        conn = lc.open_db(":memory:")
        try:
            self.assertGreaterEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], 15000)
        finally:
            conn.close()

    def test_negative_payout_lowers_balance_but_counts_as_positive_income(self):
        self.conn.execute("UPDATE accounts SET mode='prop_sim' WHERE id=?", (self.acct,))
        self.conn.commit()
        before = self.balance()
        self.append("payout", -50_000)
        self.assertEqual(self.balance(), before - 50_000)
        self.assertEqual(your_share.summary(self.conn)["total"]["paid"], 50_000)
        self.assertEqual(spend.status(self.conn)["payouts_cents"], 50_000)
        self.assertEqual(self.conn.execute("SELECT payouts_cents, net_cents FROM prop_net_result WHERE account_id=?",
                                           (self.acct,)).fetchone(), (50_000, 50_000))
        self.assertEqual(lc.verify_chain(self.conn), (True, None))

    def test_paper_commissions_do_not_drain_project_budget(self):
        self.append("fee", -5_000)
        self.append("eval_fee", -13_600)
        self.append("payout", -50_000)
        status = spend.status(self.conn)
        self.assertEqual((status["spent_cents"], status["payouts_cents"], status["net_cents"]),
                         (13_600, 50_000, 36_400))
        self.assertEqual(self.conn.execute("SELECT fees_cents, net_cents FROM prop_net_result WHERE account_id=?",
                                           (self.acct,)).fetchone(), (-13_600, 36_400))

    def test_init_refreshes_existing_view_without_changing_entries(self):
        self.append("payout", -50_000)
        entries = self.conn.execute("SELECT * FROM entries ORDER BY id").fetchall()
        self.conn.execute("DROP VIEW prop_net_result")
        self.conn.execute("CREATE VIEW prop_net_result AS SELECT account_id, 0 AS payouts_cents, "
                          "0 AS fees_cents, 0 AS net_cents FROM entries")
        self.conn.commit()
        reopened = sp.init_db(self.path)
        try:
            self.assertEqual(reopened.execute("SELECT * FROM entries ORDER BY id").fetchall(), entries)
            self.assertEqual(reopened.execute("SELECT payouts_cents FROM prop_net_result WHERE account_id=?",
                                               (self.acct,)).fetchone()[0], 50_000)
            self.assertEqual(lc.verify_chain(reopened), (True, None))
        finally:
            reopened.close()

    def test_schema_and_refreshed_view_agree(self):
        raw = lc.open_db(":memory:")
        try:
            with open(os.path.join(HERE, "ledger_schema.sql")) as f:
                raw.executescript(f.read())
            normalize = lambda sql: " ".join(sql.split())
            query = "SELECT sql FROM sqlite_master WHERE name='prop_net_result'"
            self.assertEqual(normalize(raw.execute(query).fetchone()[0]),
                             normalize(self.conn.execute(query).fetchone()[0]))
        finally:
            raw.close()


class DashboardFixes(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = os.path.join(self.temp.name, "ledger.db")
        conn = sp.init_db(self.path)
        sp.create_paper_account(conn, now=EARLIER)
        conn.close()
        self.app = dashboard.create_app(self.path, NOTES, os.path.join(self.temp.name, "hb.json"),
                                         token="regression-password", secret="regression-session")
        self.app.testing = True
        self.client = self.app.test_client()
        # Authenticate only this isolated test database; never use workspace credentials.
        with self.client.session_transaction() as session:
            session.update(ok=True, csrf="test-csrf")

    def test_invalid_control_scope_returns_400(self):
        for scope in ("abc", "", None):
            with self.subTest(scope=scope):
                data = dict(action="pause", csrf="test-csrf")
                if scope is not None:
                    data["scope"] = scope
                self.assertEqual(self.client.post("/control", data=data).status_code, 400)

    def test_core_rules_load_first_and_render_above_money_made(self):
        notes = knowledge.load_notes(NOTES)
        self.assertEqual(notes[0]["id"], "core-survival-rules")
        self.assertLess(len(notes[0]["for_bots"]), 450)
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        title = "Operating rules (how we do not lose)"
        self.assertIn(title, html)
        self.assertLess(html.index("Pause everything"), html.index(title))
        self.assertLess(html.index(title), html.index("<h2>Money made"))
        self.assertIn("long-term savings separate", html)

    def test_secure_cookie_is_opt_in(self):
        for value, expected in (("1", True), ("0", False), ("", False)):
            with self.subTest(value=value), patch.dict(os.environ, DASH_SECURE_COOKIE=value):
                app = dashboard.create_app(self.path, NOTES, "unused", token="tok", secret="session")
                self.assertIs(app.config["SESSION_COOKIE_SECURE"], expected)

    def test_route_connections_close_even_when_work_fails(self):
        cases = [
            ("/", "get", "rn.check_heartbeat", RuntimeError("fixture"), 500),
            ("/control", "post", None, None, 400),
            ("/notes/unknown-note", "post", None, None, 404),
            ("/backup", "post", None, None, 302),
            ("/improve/new", "post", "imp.add_note", ValueError("fixture"), 302),
            ("/improve/999/status", "post", "imp.set_status", ValueError("fixture"), 400),
            ("/improve/999/export", "post", "imp.export_for_claude", ValueError("fixture"), 404),
            ("/api/status", "get", "rn.check_heartbeat", RuntimeError("fixture"), 500),
        ]
        open_db = lc.open_db
        self.app.testing = False
        self.app.logger.disabled = True
        self.addCleanup(setattr, self.app.logger, "disabled", False)
        for url, method, target, error, status in cases:
            with self.subTest(url=url):
                opened = []

                def track(path):
                    conn = open_db(path)
                    opened.append(conn)
                    return conn

                from contextlib import ExitStack
                with ExitStack() as stack:
                    stack.enter_context(patch.object(dashboard.lc, "open_db", side_effect=track))
                    if target:
                        stack.enter_context(patch("dashboard." + target, side_effect=error))
                    if url == "/backup":
                        stack.enter_context(patch.object(dashboard.bk, "backup_everything",
                                                         return_value={"path": "test.zip", "files": 1}))
                        stack.enter_context(patch.object(dashboard.lc, "utc_now", side_effect=RuntimeError("fixture")))
                    response = getattr(self.client, method)(url, **(
                        {"data": dict(csrf="test-csrf", action="pause", scope="bad")} if method == "post" else {}))
                    self.assertEqual(response.status_code, status)
                self.assertTrue(opened)
                for conn in opened:
                    with self.assertRaises(sqlite3.ProgrammingError):
                        conn.execute("SELECT 1")


if __name__ == "__main__":
    unittest.main()
