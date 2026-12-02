"""Batch 5 offline guards/operations tests; no live network or broker calls."""
import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import expansion_markets as markets
import improvement_notes as imp
import ledger_chain as lc
import ops_tools as ops
import predictions
import service
import setup_paper as sp
import spend

NOW = "2026-12-01T17:00:00Z"  # Tuesday, 12:00 ET.


class WindowTests(unittest.TestCase):
    def test_stock_boundary_overnight_and_weekend(self):
        cases = [("2026-12-01T08:59:59Z", False),  # 03:59 ET
                 ("2026-12-01T09:00:00Z", True),   # 04:00 ET
                 ("2026-12-02T01:59:59Z", True),   # 20:59 ET
                 ("2026-12-02T02:00:00Z", False),  # 21:00 ET
                 ("2026-12-05T17:00:00Z", False),
                 ("2026-12-06T17:00:00Z", False)]
        for ts, expected in cases:
            with self.subTest(ts=ts):
                self.assertEqual(markets.in_stock_window(ts), expected)

    def test_dst_uses_new_york_not_fixed_offset(self):
        self.assertTrue(markets.in_stock_window("2026-07-01T08:00:00Z"))  # Summer 04:00 ET.
        self.assertFalse(markets.in_stock_window("2026-12-01T08:00:00Z"))  # Winter 03:00 ET.
        self.assertFalse(markets.in_crypto_liquidity_window("2026-07-02T00:00:00Z"))
        self.assertTrue(markets.in_crypto_liquidity_window("2026-12-02T00:00:00Z"))

    def test_stock_guard_requires_sector_and_explicit_tickers(self):
        for guard in (markets.StocksGuard(), markets.StocksGuard(sector="finance"),
                      markets.StocksGuard(tickers=("XLF",)), markets.StocksGuard(sector=" ", tickers=("XLF",)),
                      markets.StocksGuard(sector="finance", tickers="XLF")):
            self.assertFalse(guard.check_entry("XLF", NOW)["ok"])
        guard = markets.StocksGuard(sector="finance", tickers=("XLF",))
        self.assertTrue(guard.check_entry("XLF", NOW)["ok"])
        self.assertFalse(guard.check_entry("IWM", NOW)["ok"])
        self.assertFalse(guard.check_entry("XLF", "2026-12-02T03:00:00Z")["ok"])

    def test_dividend_trap_payout_and_history(self):
        self.assertTrue(markets.screen_dividend(yield_pct=3, payout_ratio_pct=60, years_paid=10)["ok"])
        self.assertTrue(markets.screen_dividend(yield_pct=10, payout_ratio_pct=75, years_paid=5)["ok"])
        result = markets.screen_dividend(yield_pct=12, payout_ratio_pct=90, years_paid=2)
        self.assertFalse(result["ok"])
        self.assertEqual(set(result["reasons"]), {"yield_trap", "unsustainable_payout_ratio", "short_payout_history"})
        self.assertFalse(markets.screen_dividend(yield_pct=1, payout_ratio_pct=20, years_paid=10)["ok"])

    def test_dividend_unknown_or_negative_inputs_fail_closed(self):
        for values in (dict(yield_pct=None), dict(yield_pct=float("nan")), dict(payout_ratio_pct=-1),
                       dict(years_paid=True), dict(years_paid=2.5), dict(min_yield=20, max_yield=10)):
            args = dict(yield_pct=3, payout_ratio_pct=50, years_paid=10)
            args.update(values)
            self.assertFalse(markets.screen_dividend(**args)["ok"])

    def test_crypto_explicit_allowlist_and_normalization(self):
        for symbol in ("BTC", "ETH", "DOGE", "SOL", "BTCUSDT", "ETH-USD", "DOGE/USD",
                       "BINANCE:SOLUSDT.P", "BTC-PERP", "/BTC", "CME:BTC1!"):
            with self.subTest(symbol=symbol):
                self.assertTrue(markets.check_crypto_entry(symbol, NOW)["ok"])
        for symbol in ("PEPE", "SHIBUSDT", "BABYDOGE", "DOGEFAKE", "NOTBTC", "", None):
            with self.subTest(symbol=symbol):
                self.assertFalse(markets.check_crypto_entry(symbol, NOW)["ok"])

    def test_crypto_blackout_exact_boundaries_and_weekends(self):
        for ts, ok in [("2026-12-01T09:00:00Z", True), ("2026-12-01T08:59:59Z", False),
                       ("2026-12-02T00:59:59Z", True), ("2026-12-02T01:00:00Z", False),
                       ("2026-12-05T17:00:00Z", False), ("2026-12-06T17:00:00Z", False)]:
            self.assertEqual(markets.check_crypto_entry("BTC", ts)["ok"], ok)

    def test_basis_math_positive_negative_and_invalid(self):
        self.assertAlmostEqual(markets.annualized_basis_pct(100, 102, 30), 24.3333333333)
        self.assertAlmostEqual(markets.annualized_basis_pct(100, 98, 365), -2)
        self.assertEqual(markets.annualized_basis_pct(100, 100, 30), 0)
        for args in ((0, 102, 30), (100, 102, 0), (100, float("inf"), 30), (100, 102, True)):
            with self.assertRaises(ValueError):
                markets.annualized_basis_pct(*args)

    def test_forex_weekend_and_rollover_boundaries(self):
        cases = [("2026-12-04T21:59:59Z", True),   # Fri 16:59
                 ("2026-12-04T22:00:00Z", False),  # Fri 17:00
                 ("2026-12-05T15:00:00Z", False),
                 ("2026-12-06T21:59:59Z", False),  # Sun 16:59
                 ("2026-12-06T22:00:00Z", False),  # Sun 17:00 rollover
                 ("2026-12-06T23:00:00Z", True),   # Sun 18:00
                 ("2026-12-01T22:00:00Z", False),  # Tue 17:00
                 ("2026-12-01T23:00:00Z", True)]
        for ts, expected in cases:
            with self.subTest(ts=ts):
                self.assertEqual(markets.in_forex_window(ts), expected)

    def test_forex_pairs_unconfigured_and_exact_pair_allowlist(self):
        self.assertFalse(markets.ForexGuard().check_entry("EURUSD", NOW)["ok"])
        guard = markets.ForexGuard(pairs=("EURUSD",))
        self.assertTrue(guard.check_entry("EURUSD", NOW)["ok"])
        self.assertFalse(guard.check_entry("GBPUSD", NOW)["ok"])
        self.assertFalse(guard.check_entry("EURUSD", "2026-12-05T15:00:00Z")["ok"])

    def test_invalid_or_missing_clocks_never_open_a_window(self):
        for clock in (None, "", "bad", "2026-12-01T17:00:00", 10, datetime(2026, 12, 1, 12)):
            for window in (markets.in_stock_window, markets.in_crypto_liquidity_window, markets.in_forex_window):
                self.assertFalse(window(clock))


class OptionsTests(unittest.TestCase):
    def spread(self, **kwargs):
        args = dict(ticker="XSP", width_cents=50_000, entry_cost_cents=20_000,
                    contracts=2, max_risk_cents=60_000)
        args.update(kwargs)
        return markets.validate_vertical_spread(**args)

    def test_exact_debit_and_credit_maximum_loss(self):
        self.assertEqual(self.spread(), dict(ok=True, max_loss_cents=40_000, reason=None))
        self.assertEqual(self.spread(is_credit=True), dict(ok=True, max_loss_cents=60_000, reason=None))
        self.assertFalse(self.spread(max_risk_cents=39_999)["ok"])
        self.assertEqual(self.spread(is_credit=True, max_risk_cents=59_999)["reason"], "risk_limit_exceeded")

    def test_undefined_or_invalid_risk_refused(self):
        for values in (dict(width_cents=0), dict(width_cents=-1), dict(contracts=0), dict(contracts=True),
                       dict(entry_cost_cents=0), dict(entry_cost_cents=50_000), dict(entry_cost_cents=50_001),
                       dict(entry_cost_cents=1.5), dict(max_risk_cents=None), dict(ticker="")):
            result = self.spread(**values)
            self.assertFalse(result["ok"])
            self.assertIsInstance(result["max_loss_cents"], int)
            self.assertTrue(result["reason"])

    def test_dte_close_and_entry_boundary(self):
        self.assertTrue(markets.check_options_guards(ticker="XSP", dte=7)["allow_entry"])
        for dte in (0, 1, -1):
            result = markets.check_options_guards(ticker="XSP", dte=dte)
            self.assertFalse(result["allow_entry"])
            self.assertTrue(result["must_close"])
        result = markets.check_options_guards(ticker="IWM", dte=6)
        self.assertFalse(result["allow_entry"])
        self.assertFalse(result["must_close"])

    def test_tlt_short_call_ex_div_and_xsp_exemption(self):
        for day in (0, 1, 2):
            result = markets.check_options_guards(ticker="TLT", dte=14, is_short_call=True, days_to_ex_div=day)
            self.assertFalse(result["allow_entry"])
            self.assertTrue(result["must_close"])
            xsp = markets.check_options_guards(ticker="XSP", dte=14, is_short_call=True, days_to_ex_div=day)
            self.assertTrue(xsp["allow_entry"])
            self.assertFalse(xsp["must_close"])
        self.assertTrue(markets.check_options_guards(ticker="TLT", dte=14, is_short_call=True,
                                                    days_to_ex_div=3)["allow_entry"])
        self.assertTrue(markets.check_options_guards(ticker="TLT", dte=14, is_short_call=False,
                                                    days_to_ex_div=1)["allow_entry"])

    def test_pdt_fourth_day_trade_under_twenty_five_thousand(self):
        args = dict(ticker="XLF", dte=14, is_day_trade=True, day_trades_5bd=3)
        result = markets.check_options_guards(**args, account_equity_cents=2_499_999)
        self.assertFalse(result["allow_entry"])
        self.assertIn("pdt_limit_reached", result["reasons"])
        self.assertTrue(markets.check_options_guards(**args, account_equity_cents=2_500_000)["allow_entry"])
        self.assertTrue(markets.check_options_guards(**args, account_equity_cents=3_000_000)["allow_entry"])
        args["day_trades_5bd"] = 2
        self.assertTrue(markets.check_options_guards(**args)["allow_entry"])
        args.update(day_trades_5bd=4, is_day_trade=False)
        self.assertTrue(markets.check_options_guards(**args)["allow_entry"])

    def test_options_unknown_inputs_fail_closed(self):
        for values in (dict(dte=float("nan")), dict(account_equity_cents=None), dict(day_trades_5bd=-1),
                       dict(days_to_ex_div=float("inf")), dict(ticker=""), dict(is_day_trade="yes")):
            args = dict(ticker="XSP", dte=14)
            args.update(values)
            self.assertFalse(markets.check_options_guards(**args)["allow_entry"])


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.conn = sp.init_db(":memory:")
        self.addCleanup(self.conn.close)

    def details(self, actor):
        return [(ts, kind, json.loads(detail)) for ts, kind, detail in self.conn.execute(
            "SELECT ts, kind, detail FROM log_events WHERE actor=? ORDER BY id", (actor,))]

    def test_sec_filing_scrubs_and_uses_filing_not_event_clock(self):
        filed = "2026-11-30T16:00:00Z"
        markets.log_sec_filing(self.conn, ticker="ABC", form_type="4", filed_ts=filed,
                               event_date="2026-11-20", summary="Untrusted text token=not-a-real-secret",
                               now=NOW)
        ts, kind, record = self.details("filings_reader")[0]
        self.assertEqual((ts, kind, record["filed_ts"]), (filed, "signal", filed))
        self.assertEqual(record["event_date"], "2026-11-20")
        self.assertNotIn("not-a-real-secret", record["summary"])
        self.assertIn("untrusted", record["content_type"])
        self.assertEqual(record["observed_ts"], NOW)

    def test_sec_forms_and_future_or_naive_filings_refused(self):
        for form in ("4", "13D", "8-K", "10-Q", "10-K"):
            markets.log_sec_filing(self.conn, ticker="ABC", form_type=form, filed_ts=NOW, now=NOW)
        self.assertEqual(len(self.details("filings_reader")), 5)
        for values in (dict(form_type="unknown"), dict(filed_ts="2026-12-02T17:00:00Z"),
                       dict(filed_ts="2026-12-01T17:00:00"), dict(filed_ts=None)):
            args = dict(ticker="ABC", form_type="4", filed_ts=NOW, now=NOW)
            args.update(values)
            with self.assertRaises(ValueError):
                markets.log_sec_filing(self.conn, **args)

    def test_override_help_hurt_neutral_and_signed_dollar_impact(self):
        for action, bot, actual in (("skip", -500, 0), ("manual_exit", 200, 100),
                                    ("resize", -200, -200), ("pause", 100, 300), ("other", 0, -50)):
            ops.log_override(self.conn, action=action, bot_would_have_cents=bot, actual_cents=actual,
                             reason="Owner comparison", now=NOW)
        self.assertEqual(ops.override_summary(self.conn),
                         dict(count=5, helped=2, hurt=2, neutral=1, net_impact_cents=550))
        self.assertTrue(all(kind == "note" for _, kind, _ in self.details("override_scorecard")))

    def test_override_validates_and_scrubs_reason(self):
        aid = sp.create_paper_account(self.conn, now=NOW)
        ops.log_override(self.conn, account_id=aid, action="pause", bot_would_have_cents=-1,
                         actual_cents=0, reason="password=not-a-real-password", now=NOW)
        self.assertNotIn("not-a-real-password", self.details("override_scorecard")[-1][2]["reason"])
        for changes in (dict(action="trade"), dict(bot_would_have_cents=True), dict(actual_cents=1.2),
                        dict(reason=""), dict(account_id=999)):
            args = dict(action="skip", bot_would_have_cents=0, actual_cents=0, reason="comparison")
            args.update(changes)
            with self.assertRaises(ValueError):
                ops.log_override(self.conn, **args)

    def test_rule_baseline_unchanged_and_changed_never_edit_owner_rules(self):
        predictions.set_venue_rules(
            self.conn, platform="kalshi", market_type="weather_high", settlement_source="Owner source",
            cutoff_rule="Owner cutoff", tie_rule="Owner tie", fee_formula="Owner fees",
            eligibility_note="Shadow only", rules_checked_on="2026-12-01", now=NOW)
        before = predictions.get_venue_rules(self.conn, "kalshi", "weather_high")
        page = [dict(name="Official rules", url="https://example.com/rules")]
        notify = Mock()
        result = ops.check_rule_pages(self.conn, page, fetch=lambda _: "Original  rules\nhere", notify=notify, now=NOW)
        self.assertEqual(result[0]["status"], "baseline")
        self.assertEqual(imp.open_count(self.conn), 0)
        notify.assert_not_called()
        result = ops.check_rule_pages(self.conn, page, fetch=lambda _: " Original rules here ", notify=notify, now=NOW)
        self.assertEqual(result[0]["status"], "unchanged")
        self.assertEqual(len(self.details("rule_watcher")), 1)
        result = ops.check_rule_pages(self.conn, page, fetch=lambda _: "Revised rules", notify=notify, now=NOW)
        self.assertEqual(result[0]["status"], "changed")
        note = imp.list_notes(self.conn)[0]
        self.assertEqual((note["source"], note["area"], note["severity"]), ("rule_watcher", "risk", "attention"))
        self.assertEqual(self.conn.execute("SELECT severity FROM alerts").fetchall(), [("attention",)])
        notify.assert_called_once()
        self.assertEqual(predictions.get_venue_rules(self.conn, "kalshi", "weather_high"), before)
        self.assertEqual([kind for _, kind, _ in self.details("rule_watcher")], ["config_change", "config_change"])

    def test_rule_alert_dedupes_and_changed_body_is_never_persisted(self):
        page = [dict(name="Rules", url="https://example.com/rules")]
        notify = Mock()
        for body in ("one", "two password=never-store-this", "three"):
            ops.check_rule_pages(self.conn, page, fetch=lambda _, b=body: b, now=NOW, notify=notify)
        notify.assert_called_once()
        self.assertEqual(imp.open_count(self.conn), 2)
        self.assertNotIn("never-store-this", json.dumps(self.details("rule_watcher")))
        self.assertEqual(len(self.details("rule_watcher")), 3)

    def test_fetch_error_does_not_crash_or_replace_last_good_hash(self):
        pages = [dict(name="Rules", url="https://example.com/rules")]
        ops.check_rule_pages(self.conn, pages, fetch=lambda _: "original", now=NOW)
        failed = Mock(side_effect=RuntimeError("token=never-log-this"))
        result = ops.check_rule_pages(self.conn, pages, fetch=failed, now=NOW)
        self.assertEqual(result[0]["status"], "error")
        self.assertNotIn("never-log-this", json.dumps(self.details("rule_watcher")))
        result = ops.check_rule_pages(self.conn, pages, fetch=lambda _: "original", now=NOW)
        self.assertEqual(result[0]["status"], "unchanged")
        self.assertEqual(imp.open_count(self.conn), 0)

    def test_rule_urls_are_independent_and_query_tokens_not_logged(self):
        pages = [dict(name="A", url="https://example.com/a?token=never-record-this"),
                 dict(name="B", url="https://example.com/b")]
        result = ops.check_rule_pages(self.conn, pages, fetch=lambda _: "same", now=NOW)
        self.assertEqual([r["status"] for r in result], ["baseline", "baseline"])
        self.assertNotIn("never-record-this", json.dumps(self.details("rule_watcher")))
        bad = [dict(name="Private", url="http://localhost/private")]
        fetch = Mock()
        self.assertEqual(ops.check_rule_pages(self.conn, bad, fetch=fetch, now=NOW)[0]["status"], "error")
        fetch.assert_not_called()

    def test_rule_empty_response_is_an_error_and_no_baseline(self):
        result = ops.check_rule_pages(self.conn, [dict(name="Rules", url="https://example.com/rules")],
                                      fetch=lambda _: "", now=NOW)
        self.assertEqual(result[0]["status"], "error")
        self.assertEqual(self.details("rule_watcher")[0][1], "error")

    def test_default_rule_fetch_uses_get_without_credentials_offline(self):
        response = io.BytesIO(b"Public official rules")
        response.geturl = lambda: "https://example.com/rules"
        with patch("urllib.request.urlopen", return_value=response) as opener:
            result = ops.check_rule_pages(self.conn, [dict(name="Rules", url="https://example.com/rules")], now=NOW)
        self.assertEqual(result[0]["status"], "baseline")
        request = opener.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)
        self.assertNotIn("Authorization", request.headers)
        self.assertEqual(opener.call_args.kwargs["timeout"], 15)

    def test_digest_empty_ledger_all_requested_sections(self):
        before = self.conn.total_changes
        with patch("urllib.request.urlopen", side_effect=AssertionError("no network")):
            result = ops.generate_weekly_digest(self.conn, now=NOW)
        self.assertIsNone(result["path"])
        for text in ("Paper / simulated trading results", "Live trading results", "strategy scorecards",
                     "Prediction students", "Open improvement notes: 0", "Spending plan", "Backups",
                     "Human override scorecard", "No spending plan", "insufficient data"):
            self.assertIn(text, result["text"])
        self.assertEqual(before, self.conn.total_changes)

    def test_digest_paper_live_never_combined_and_includes_overrides(self):
        paper = sp.create_paper_account(self.conn, name="paper", now="2026-10-01T00:00:00Z")
        live = self.conn.execute("INSERT INTO accounts (name, market, mode, platform, created_ts) "
                                 "VALUES ('historical live','futures','live','historical-only',?)", (NOW,)).lastrowid
        self.conn.commit()
        for aid, ts, amount in ((paper, NOW, 1200), (paper, "2026-11-01T17:00:00Z", 300),
                                (live, NOW, -500)):
            lc.append_entry(self.conn, ts=ts, account_id=aid, entry_type="realized_pnl",
                            amount_cents=amount, asset="MNQ", reasoning="Offline historical fixture")
        spend.set_plan(self.conn, 10_000, "2026-12-31", now=NOW)
        ops.log_override(self.conn, action="skip", bot_would_have_cents=-700, actual_cents=0, reason="comparison", now=NOW)
        text = ops.generate_weekly_digest(self.conn, now=NOW)["text"]
        paper_section, live_section = text.split("## Live trading results")
        self.assertIn("Last 7 days: $12.00. All time: $15.00.", paper_section)
        self.assertIn("Last 7 days: $-5.00. All time: $-5.00.", live_section)
        self.assertNotIn("$10.00", text)  # Never adds paper $15 to live -$5.
        self.assertIn("Net counterfactual impact: $7.00", text)
        self.assertIn("Budget $100.00", text)

    def test_digest_saves_markdown_sends_short_optional_notification(self):
        notify = Mock()
        with tempfile.TemporaryDirectory() as folder:
            result = ops.generate_weekly_digest(self.conn, reports_dir=folder, now=NOW, notify=notify)
            self.assertEqual(os.path.basename(result["path"]), "weekly-2026-12-01.md")
            with open(result["path"], encoding="utf-8") as file:
                self.assertEqual(file.read(), result["text"])
        notify.assert_called_once()
        payload = notify.call_args.args[0]
        self.assertEqual((payload["title"], payload["severity"]), ("Weekly trading bots digest", "info"))
        self.assertLess(len(payload["detail"]), 400)
        self.assertNotIn("#", payload["detail"])

    def test_digest_backup_info_and_failed_phone_delivery(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "manifest.jsonl"), "w") as file:
                file.write(json.dumps(dict(made="20261201T120000Z", file="ledger-test.db")) + "\n")
            result = ops.generate_weekly_digest(self.conn, backup_dir=folder, now=NOW,
                                                 notify=Mock(side_effect=RuntimeError("secret=do-not-log")))
            self.assertIn("20261201T120000Z", result["text"])
            self.assertIn("ledger-test.db", result["text"])
            self.assertIn("could not be delivered", result["text"])
            self.assertNotIn("do-not-log", result["text"])

    def test_digest_reads_strategy_on_snapshot_without_registering_on_source(self):
        account = sp.create_paper_account(self.conn, now=NOW)
        trade = dict(account_id=account, bot="unregistered", instrument="MNQ", pnl_cents=100)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM strategies").fetchone()[0], 0)
        with patch.object(ops.scorecards, "round_trips", return_value=[trade]):
            text = ops.generate_weekly_digest(self.conn, now=NOW)["text"]
        self.assertIn("unregistered (futures): 1 trades", text)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM strategies").fetchone()[0], 0)

    def test_digest_refuses_uncommitted_source_instead_of_hanging_backup(self):
        self.conn.execute("INSERT INTO log_events (ts, actor, kind) VALUES (?, 'test', 'note')", (NOW,))
        with self.assertRaisesRegex(ValueError, "pending transaction"):
            ops.generate_weekly_digest(self.conn, now=NOW)
        self.conn.rollback()

    def test_digest_prediction_students_and_open_improvement_note(self):
        for metric in ("high", "low"):
            student = f"weather_{metric}_meteorologist"
            predictions.log_prediction(self.conn, event_id=metric, student=student, platform="kalshi",
                                       market_type=f"weather_{metric}", outcome_label="above", prob=.7,
                                       market_ask=.8, action="pass", now=NOW)
            predictions.resolve_event(self.conn, event_id=metric, platform="kalshi", winning_outcome="above", now=NOW)
        imp.add_note(self.conn, source="test", area="risk", severity="attention",
                     title="Owner review", what_happened="Review source data", now=NOW)
        text = ops.generate_weekly_digest(self.conn, now=NOW)["text"]
        for student in ("weather_high_meteorologist", "weather_low_meteorologist"):
            self.assertIn(f"{student}: 1 independent resolved events, Brier 0.0900; insufficient data", text)
        self.assertIn("Open improvement notes: 1", text)

    def test_rule_error_does_not_stop_other_configured_pages(self):
        pages = [dict(name="Unavailable", url="https://example.com/offline"),
                 dict(name="Available", url="https://example.com/public")]
        def fetch(url):
            if url.endswith("offline"):
                raise OSError("network unavailable")
            return "Official rule text"
        self.assertEqual([r["status"] for r in ops.check_rule_pages(self.conn, pages, fetch=fetch, now=NOW)],
                         ["error", "baseline"])

    def test_helpers_never_create_orders_or_change_schema(self):
        schema = self.conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall()
        ops.log_override(self.conn, action="other", bot_would_have_cents=0, actual_cents=0, reason="comparison", now=NOW)
        ops.check_rule_pages(self.conn, [dict(name="Rules", url="https://example.com/rules")], fetch=lambda _: "A", now=NOW)
        markets.log_sec_filing(self.conn, ticker="ABC", form_type="10-K", filed_ts=NOW, now=NOW)
        ops.generate_weekly_digest(self.conn, now=NOW)
        self.assertEqual(schema, self.conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall())
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 0)


class CommandTests(unittest.TestCase):
    def test_weekly_digest_command_on_empty_db_is_read_only_and_offline(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "empty.db")
            sp.init_db(path).close()
            with open(path, "rb") as file:
                before = file.read()
            output = io.StringIO()
            with patch.object(service, "DB", path), patch.dict(os.environ, {"DATA_ROOT": ""}), \
                 patch("urllib.request.urlopen", side_effect=AssertionError("no network")), \
                 contextlib.redirect_stdout(output):
                service.main(["service.py", "weekly-digest"])
            self.assertIn("Weekly trading bots digest", output.getvalue())
            with open(path, "rb") as file:
                self.assertEqual(before, file.read())

    def test_weekly_digest_saves_to_data_root_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "empty.db")
            sp.init_db(path).close()
            with patch.object(service, "DB", path), patch.dict(os.environ, {"DATA_ROOT": folder}), \
                 contextlib.redirect_stdout(io.StringIO()):
                service.main(["service.py", "weekly-digest"])
            names = os.listdir(os.path.join(folder, "reports"))
            self.assertEqual(len(names), 1)
            self.assertTrue(names[0].startswith("weekly-") and names[0].endswith(".md"))

    def test_missing_or_uninitialized_database_stays_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "missing.db")
            result = ops.weekly_digest_from_path(path, now=NOW)
            self.assertFalse(os.path.exists(path))
            self.assertIn("in-memory database only", result["text"])
            sqlite3.connect(path).close()
            ops.weekly_digest_from_path(path, now=NOW)
            with contextlib.closing(sqlite3.connect(path)) as conn:
                self.assertEqual(conn.execute("SELECT name FROM sqlite_master").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
