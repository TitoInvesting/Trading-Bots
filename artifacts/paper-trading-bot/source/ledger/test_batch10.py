"""Offline NT8 import/bridge checks. Temporary ledgers, fake tokens, no network."""
import contextlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import bots
import circuit_breaker as cb
import dashboard
import ledger_chain as lc
import lucid_rules
import market_data as md
import ninjatrader_bridge as bridge
import paper_broker as pb
import service
import setup_paper as sp

NOW = "2026-12-01T15:00:00Z"


class NinjaLoaderTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def file(self, data, suffix=".txt"):
        path = Path(self.folder.name) / ("bars" + suffix)
        path.write_text(data, encoding="utf-8")
        return path

    def test_semicolon_headers_bad_rows_and_oldest_first(self):
        path = self.file("Time;Open;High;Low;Close;Volume\n"
                         "20261201 150100;20001;20003;20000;20002;12\n"
                         "garbage\n20261301 150000;1;2;1;2\n20261201 150000;bad;2;1;2\n"
                         "20261201 150000;20000;20002;19999;20001;10\n")
        data, bad = md.load_ninjatrader(path, "MNQ")
        self.assertEqual(bad, 4)
        self.assertEqual([b["ts"] for b in data["MNQ"]], ["2026-12-01T15:00:00Z", "2026-12-01T15:01:00Z"])
        self.assertEqual(data["MNQ"][0]["c"], 20001.0)
        self.assertIsInstance(data["MNQ"][0]["o"], float)

    def test_comma_subseconds_and_explicit_timezone(self):
        path = self.file("\n20261201 100000 1234567,20000,20002,19999,20001,10\n", ".csv")
        data, bad = md.load_ninjatrader(path, "MNQ", tz="America/New_York")
        self.assertEqual(bad, 0)
        self.assertEqual(data["MNQ"][0]["ts"], NOW)

    def test_zip_is_streamed_without_extraction(self):
        path = Path(self.folder.name) / "bars.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("folder/", "")
            archive.writestr("../../not-extracted.txt", "20261201 150000;1;2;0.5;1.5;10\n")
        data, bad = md.load_ninjatrader(path, "MES")
        self.assertEqual((len(data["MES"]), bad), (1, 0))
        self.assertEqual(list(Path(self.folder.name).iterdir()), [path])

    def test_empty_zip_is_a_clear_error(self):
        path = Path(self.folder.name) / "empty.zip"
        with zipfile.ZipFile(path, "w"):
            pass
        with self.assertRaisesRegex(ValueError, "no files"):
            md.load_ninjatrader(path, "MNQ")

    def test_nonfinite_invalid_dates_and_bom_header_are_counted(self):
        path = self.file("\ufeffTime;O;H;L;C\n20261201 150000;nan;2;1;2\n"
                         "20261201 250000;1;2;1;2\n20261201 150000;1;2;0.5;1.5\n")
        data, bad = md.load_ninjatrader(path, "MNQ")
        self.assertEqual((len(data["MNQ"]), bad), (1, 3))

    def test_auto_detects_ninja_semicolon_and_comma_after_header(self):
        for delimiter in (";", ","):
            path = self.file("Time" + delimiter + "Open\n" +
                             delimiter.join(("20261201 150000", "1", "2", "0.5", "1.5")) + "\n")
            with patch.object(md, "load_ninjatrader", wraps=md.load_ninjatrader) as loader:
                data, bad = md.load_bars_auto(path, "MNQ")
                loader.assert_called_once_with(path, "MNQ")
            self.assertEqual((data["MNQ"][0]["ts"], bad), (NOW, 1))

    def test_auto_preserves_firstrate_results_and_eastern_timezone(self):
        path = self.file("datetime,open,high,low,close,volume\n2026-12-01 10:00:00,1,2,0.5,1.5,10\n", ".csv")
        expected = md.load_firstrate(path, "MNQ")
        with patch.object(md, "load_firstrate", wraps=md.load_firstrate) as loader:
            self.assertEqual(md.load_bars_auto(path, "MNQ"), expected)
            loader.assert_called_once_with(path, "MNQ")
        self.assertEqual(expected[0]["MNQ"][0]["ts"], NOW)

    def test_auto_detects_both_formats_inside_zip(self):
        for text in ("20261201 150000;1;2;0.5;1.5\n", "2026-12-01 10:00:00,1,2,0.5,1.5\n"):
            path = Path(self.folder.name) / "export.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("bars.txt", text)
            self.assertEqual(md.load_bars_auto(path, "MNQ")[0]["MNQ"][0]["ts"], NOW)

    def test_research_commands_use_auto_loader(self):
        bars = {"MNQ": [dict(ts=NOW, o=1, h=2, l=.5, c=1.5)]}
        for command in ("cost-stress", "holdout", "eval-sim"):
            args = ["service.py", command, "offline-export.txt", "MNQ"]
            if command == "holdout":
                args.append("offline-strategy")
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch("sys.argv", args))
                loader = stack.enter_context(patch.object(md, "load_bars_auto", return_value=(bars, 0)))
                stack.enter_context(patch("backtest.cost_stress", return_value={}))
                stack.enter_context(patch("backtest.cost_stress_lines", return_value=[]))
                stack.enter_context(patch("backtest.holdout_test", return_value={}))
                stack.enter_context(patch("backtest.holdout_lines", return_value=[]))
                stack.enter_context(patch("backtest.run_backtest", return_value={"trips": []}))
                stack.enter_context(patch("prop_eval_sim.simulate", return_value={}))
                stack.enter_context(patch("prop_eval_sim.lines", return_value=[]))
                stack.enter_context(patch.object(sp, "init_db", return_value=Mock()))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                service.main(args)
                loader.assert_called_once_with(args[2], args[3])


class BridgeTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, LEDGER_BACKEND="sqlite", NT_BRIDGE_TOKEN="", DASH_TOTP_SECRET="")
        env.start()
        self.addCleanup(env.stop)
        network = patch("urllib.request.urlopen", side_effect=AssertionError("No network allowed"))
        network.start()
        self.addCleanup(network.stop)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.db = os.path.join(self.folder.name, "ledger.db")
        self.conn = sp.init_db(self.db)
        self.addCleanup(self.conn.close)
        self.account = sp.create_paper_account(self.conn, now="2026-11-30T15:00:00Z")
        self.sync = Mock()
        self.app = self.app_for(nt_bridge_token="offline-bridge-token", sync_fn=self.sync)
        self.client = self.app.test_client()

    def app_for(self, **kwargs):
        app = dashboard.create_app(self.db, self.folder.name, os.path.join(self.folder.name, "heartbeat.json"),
                                   token="offline-dashboard-token", secret="offline-cookie-secret", **kwargs)
        app.config["TESTING"] = True
        return app

    def payload(self, i=0, **changes):
        stamp = datetime.fromisoformat(NOW.replace("Z", "+00:00")) + timedelta(minutes=i)
        close = 20000.0 + 4 * i
        result = dict(instrument="MNQ", ts=stamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
                      o=close, h=close + 1, l=close - 1, c=close, bot="trend")
        return dict(result, **changes)

    def post(self, payload=None, token="offline-bridge-token"):
        return self.client.post("/api/ninjatrader/bar", json=payload if payload is not None else self.payload(),
                                headers={"Authorization": "Bearer " + token})

    def count(self, table):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def signals(self):
        return self.conn.execute("SELECT COUNT(*) FROM log_events WHERE actor='nt_bridge' AND kind='signal'").fetchone()[0]

    def instruction(self, kind, account=None, issued_by="offline-owner"):
        self.conn.execute("INSERT INTO instructions (ts,account_id,kind,payload,issued_by) VALUES (?,?,?,?,?)",
                          (NOW, account, kind, "{}", issued_by))
        self.conn.commit()

    def mode_account(self, mode):
        row = self.conn.execute("INSERT INTO accounts (name,market,mode,platform,created_ts) VALUES (?,?,?,?,?)",
                                (mode + "-account", "futures", mode, "offline", NOW))
        self.conn.commit()
        return row.lastrowid

    def open_position(self, instrument="MNQ"):
        p = dict(order_uid="offline-initial-" + instrument, account_id=self.account, proposed_by="offline",
                 instrument=instrument, side="buy", quantity=1, entry_price=20000, stop_price=19900,
                 leverage=None, margin_per_unit_cents=50000, risk_cents=20100, reasoning="offline setup")
        result = cb.evaluate(self.conn, p, now=NOW)
        self.assertEqual(result["decision"], "approved", result["reasons"])
        pb.execute(self.conn, result["order_id"], 20000, NOW)

    def test_disabled_without_configured_token(self):
        client = self.app_for().test_client()
        response = client.post("/api/ninjatrader/bar", json=self.payload())
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json["error"], "NinjaTrader bridge disabled (set NT_BRIDGE_TOKEN)")
        self.assertEqual(self.signals(), 0)

    def test_token_from_environment_enables_bridge(self):
        with patch.dict(os.environ, NT_BRIDGE_TOKEN="offline-environment-token"):
            client = self.app_for().test_client()
        response = client.post("/api/ninjatrader/bar", json=self.payload(),
                               headers={"Authorization": "Bearer offline-environment-token"})
        self.assertEqual(response.status_code, 200)

    def test_missing_bad_and_malformed_bearer_tokens_return_json_401(self):
        for headers in ({}, {"Authorization": "Bearer bad"}, {"Authorization": "offline-bridge-token"},
                        {"Authorization": "Basic offline-bridge-token"}):
            response = self.client.post("/api/ninjatrader/bar", json=self.payload(), headers=headers)
            self.assertEqual(response.status_code, 401)
            self.assertIn("error", response.json)
            self.assertNotIn("Location", response.headers)
        self.assertEqual(self.signals(), 0)
        self.sync.assert_not_called()

    def test_invalid_json_and_nonobjects_return_400(self):
        for body in ("{broken", "[]", "null", '"text"'):
            response = self.client.post("/api/ninjatrader/bar", data=body, content_type="application/json",
                                        headers={"Authorization": "Bearer offline-bridge-token"})
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.signals(), 0)

    def test_live_account_is_refused_before_any_writes_or_broker_calls(self):
        live = self.mode_account("live")
        before = self.count("log_events")
        with patch.object(pb, "check_stops") as stops, patch.object(pb, "execute") as execute:
            response = self.post(self.payload(account_id=live))
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.json["error"], bridge.LIVE_REFUSAL)
            stops.assert_not_called()
            execute.assert_not_called()
        self.assertEqual(self.count("log_events"), before)
        self.assertEqual(self.count("equity_marks"), 0)
        self.sync.assert_not_called()

    def test_unknown_account_returns_404(self):
        self.assertEqual(self.post(self.payload(account_id=999999)).status_code, 404)

    def test_default_account_and_explicit_prop_sim_are_supported(self):
        self.assertEqual(self.post().json["account_id"], self.account)
        prop = self.mode_account("prop_sim")
        response = self.post(self.payload(account_id=prop))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["account_id"], prop)

    def test_unknown_instrument_and_bot_are_bad_requests(self):
        for changes in (dict(instrument="NQ"), dict(instrument=["MNQ"]), dict(bot="auto-live"), dict(bot=None)):
            self.assertEqual(self.post(self.payload(**changes)).status_code, 400)
        self.assertEqual(self.signals(), 0)

    def test_invalid_ohlc_and_non_utc_timestamp_are_logged_and_refused(self):
        for changes in (dict(h=19000), dict(l=21000), dict(c=float("nan")), dict(o=True),
                        dict(c="20000"), dict(c=-1), dict(ts="not-time"),
                        dict(ts="2026-12-01T15:00:00"), dict(ts="2026-12-01T15:00:00-05:00")):
            with self.subTest(changes=changes):
                self.assertEqual(self.post(self.payload(**changes)).status_code, 400)
        self.assertEqual(self.signals(), 0)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM log_events WHERE actor='nt_bridge' AND kind='error'").fetchone()[0], 9)
        self.assertEqual(self.count("orders"), 0)

    def test_sequence_rejects_older_unseen_bars_and_large_close_jumps(self):
        self.assertEqual(self.post(self.payload(2)).status_code, 200)
        self.assertEqual(self.post(self.payload(1)).status_code, 400)
        self.assertEqual(self.post(self.payload(3, o=30000, h=30001, l=29999, c=30000)).status_code, 400)
        self.assertEqual(self.signals(), 1)

    def test_system_and_account_pause_record_bars_and_marks_without_orders(self):
        for i, account in enumerate((None, self.account)):
            self.instruction("resume")
            self.instruction("pause", account)
            response = self.post(self.payload(i))
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json["paused"])
            self.assertIsNone(response.json["decision"])
        self.assertEqual((self.signals(), self.count("equity_marks"), self.count("orders")), (2, 2, 0))

    def test_resumed_trend_uses_breaker_paper_fill_and_sync_callback(self):
        self.instruction("pause")
        self.assertTrue(self.post().json["paused"])
        self.instruction("resume")
        with patch.object(cb, "evaluate", wraps=cb.evaluate) as breaker, patch.object(pb, "execute", wraps=pb.execute) as broker:
            results = [self.post(self.payload(i)) for i in range(1, 24)]
            self.assertTrue(all(r.status_code == 200 for r in results))
            self.assertTrue(any(r.json["decision"] == "approved" for r in results))
            self.assertGreaterEqual(breaker.call_count, 1)
            self.assertGreaterEqual(broker.call_count, 1)
        self.assertGreater(self.count("fills"), 0)
        self.assertEqual(self.signals(), 24)
        self.assertEqual(self.sync.call_count, 24)
        self.assertEqual(self.count("equity_marks"), 24)
        self.assertTrue(lc.verify_chain(self.conn)[0])

    def test_duplicate_timestamp_never_repeats_stops_watchdogs_marks_or_fill(self):
        first = self.post()
        with patch.object(pb, "check_stops") as stops, patch.object(bridge.watchdog, "check_open_loss") as watchdog:
            duplicate = self.post(self.payload(c=19000, l=18999))
            self.assertEqual(duplicate.status_code, 200)
            self.assertTrue(duplicate.json["duplicate"])
            stops.assert_not_called()
            watchdog.assert_not_called()
        self.assertEqual(first.json["ts"], duplicate.json["ts"])
        self.assertEqual((self.signals(), self.count("equity_marks")), (1, 1))
        self.assertEqual(self.sync.call_count, 2)  # notification, not another simulation

    def test_default_pullback_is_selected_and_no_login_cookie_is_created(self):
        payload = self.payload()
        del payload["bot"]
        with patch.object(bots, "PullbackBot", wraps=bots.PullbackBot) as selected:
            response = self.post(payload)
            selected.assert_called_once_with("nt-pullback", "MNQ")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Set-Cookie", response.headers)

    def test_manual_pause_still_checks_stops_without_bypassing_breaker(self):
        self.open_position()
        self.instruction("pause")
        response = self.post(self.payload(o=19920, h=19930, l=19840, c=19850))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json["stops"])
        self.assertIn("paused_system", response.json["stops"][0]["refused"])
        self.assertEqual(pb.position_state(self.conn, self.account, "MNQ")[0], 1)
        self.assertEqual(self.count("fills"), 1)

    def test_watchdog_pause_allows_existing_protective_stop_exit(self):
        self.open_position()
        self.instruction("pause", self.account, issued_by="watchdog")
        response = self.post(self.payload(o=19920, h=19930, l=19840, c=19850))
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(response.json["stops"][0]["fill"])
        self.assertEqual(pb.position_state(self.conn, self.account, "MNQ")[0], 0)
        self.assertTrue(response.json["paused"])

    def test_pause_and_flatten_refusal_raise_urgent_alerts(self):
        check = dict(applies=False, paused_now=True, flatten_now=True, reasons=["offline_flatten"])
        with patch.object(bridge.watchdog, "check_lucid", return_value=check), \
                patch.object(pb, "flatten_all", return_value=[dict(instrument="MES", refused=["no_bar_price"])]) as flatten:
            response = self.post()
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json["paused"])
            self.assertIsNone(response.json["decision"])
            flatten.assert_called_once()
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM alerts WHERE severity='urgent'").fetchone()[0], 2)

    def test_flatten_exception_fails_closed_with_urgent_alert(self):
        check = dict(applies=False, paused_now=False, flatten_now=True, reasons=["offline_flatten"])
        with patch.object(bridge.watchdog, "check_lucid", return_value=check), \
                patch.object(pb, "flatten_all", side_effect=RuntimeError("offline failure")):
            response = self.post()
        self.assertTrue(response.json["paused"])
        self.assertEqual(response.json["flattens"][0]["refused"], ["paper_flatten_failed"])
        self.assertEqual(self.count("orders"), 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM alerts WHERE severity='urgent'").fetchone()[0], 1)

    def test_lucid_records_only_one_equity_mark(self):
        acct = lucid_rules.add_lucid_account(self.conn, name="offline-lucid", size_dollars=50000,
                                             instrument_caps={"MNQ": 2}, rules_checked_on=NOW[:10],
                                             mode="prop_sim", now=NOW)
        response = self.post(self.payload(account_id=acct))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM equity_marks WHERE account_id=?", (acct,)).fetchone()[0], 1)

    def test_concurrent_identical_bars_are_claimed_only_once(self):
        def run(_):
            conn = lc.open_db(self.db)
            try:
                return bridge.process_bar(conn, self.payload())
            finally:
                conn.close()
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(run, range(3)))
        self.assertEqual(sum(not r["duplicate"] for r in results), 1)
        self.assertEqual((self.signals(), self.count("equity_marks")), (1, 1))

    def test_connections_close_for_success_and_rejection(self):
        opened = []
        original = lc.open_db

        class Tracked:
            def __init__(self, conn):
                self.conn, self.closes = conn, 0
            def __getattr__(self, name):
                return getattr(self.conn, name)
            def close(self):
                self.closes += 1
                self.conn.close()

        def open_tracked(path):
            conn = Tracked(original(path))
            opened.append(conn)
            return conn
        with patch("dashboard.lc.open_db", side_effect=open_tracked):
            self.assertEqual(self.post().status_code, 200)
            self.assertEqual(self.post(self.payload(1, c=-1)).status_code, 400)
        self.assertTrue(all(c.closes == 1 for c in opened))


if __name__ == "__main__":
    unittest.main()
