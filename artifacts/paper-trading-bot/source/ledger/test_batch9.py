"""Offline predictions UI checks: temporary ledgers, Flask clients, mocked public feeds."""
import os
import secrets
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from unittest.mock import MagicMock, Mock, patch

import dashboard
import ledger_chain as lc
import predictions
import setup_paper as sp


def rules(**changes):
    fields = dict(platform="kalshi", market_type="weather_high", settlement_source="Official station",
                  cutoff_rule="Midnight", tie_rule="Official final value", fee_formula="Owner verified",
                  eligibility_note="Shadow only", rules_checked_on=datetime.now(timezone.utc).date().isoformat())
    return dict(fields, **changes)


class Forms(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.forms, self.current = [], None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.current = dict(attrs, fields={})
        elif self.current is not None and tag in ("input", "textarea", "select") and "name" in attrs:
            self.current["fields"][attrs["name"]] = attrs

    def handle_endtag(self, tag):
        if tag == "form" and self.current is not None:
            self.forms.append(self.current)
            self.current = None


class PredictionsDashboardTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, LEDGER_BACKEND="sqlite", DASH_TOTP_SECRET="")
        env.start()
        self.addCleanup(env.stop)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.db = os.path.join(self.directory.name, "test.db")
        self.conn = sp.init_db(self.db)
        self.addCleanup(self.conn.close)
        self.account = sp.create_paper_account(self.conn)
        self.fetcher = Mock(return_value=[])
        self.app = dashboard.create_app(
            self.db, os.path.join(os.path.dirname(__file__), "research_notes"),
            os.path.join(self.directory.name, "heartbeat.json"), token="offline-token",
            secret="offline-cookie-secret", poly_fetcher=self.fetcher)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        network = patch("urllib.request.urlopen", side_effect=AssertionError("No network in Batch 9 tests"))
        network.start()
        self.addCleanup(network.stop)

    def login(self):
        self.assertEqual(self.client.post("/login", data={"token": "offline-token"}).status_code, 302)
        with self.client.session_transaction() as session:
            self.csrf = session["csrf"]
        return self.csrf

    def save_rules(self, **changes):
        self.assertEqual(self.client.post("/to-add/rules", data=dict(csrf=self.csrf, **rules(**changes))).status_code, 302)

    def log(self, **changes):
        fields = dict(event_id="station-day", student="weather-student", platform="kalshi",
                      market_type="weather_high", outcome_label="Yes", prob="0.7", market_ask="0.6",
                      fee_est="0.02", action="bet", stake_cents="500",
                      max_event_stake_cents="1000", reasoning="An offline forecast")
        fields.update(changes)
        return self.client.post("/predictions/log", data=dict(csrf=self.csrf, **fields))

    def resolve(self, **changes):
        fields = dict(event_id="station-day", platform="kalshi", winning_outcome="Yes", official_value="74 F")
        fields.update(changes)
        return self.client.post("/predictions/resolve", data=dict(csrf=self.csrf, **fields))

    def html(self, query=""):
        response = self.client.get("/predictions" + query)
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def count(self, record_type):
        return sum(r.get("record_type") == record_type for _, r in predictions._records(self.conn, "predictions"))

    def test_get_and_all_posts_require_login(self):
        self.assertEqual(self.client.get("/predictions").location, "/login")
        for path in ("log", "resolve", "scan-polymarket"):
            self.assertEqual(self.client.post("/predictions/" + path, data={"csrf": "fake"}).location, "/login")
        self.fetcher.assert_not_called()
        self.assertEqual(self.count("prediction"), 0)
        self.assertEqual(self.count("resolution"), 0)

    def test_navigation_on_all_dashboard_pages(self):
        self.login()
        for path in ("/", "/decisions", "/scorecards", "/improvements", "/to-add", "/share",
                     f"/account/{self.account}", "/predictions"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b'href="/predictions"', response.data)
                self.assertIn(b"Predictions", response.data)

    def test_action_filter_rejects_invalid_and_accepts_valid(self):
        self.login()
        for action in ("trade", "BET", "all", "' OR 1=1"):
            self.assertEqual(self.client.get("/predictions", query_string={"action": action}).status_code, 400)
        for action in ("", "bet", "pass"):
            self.assertEqual(self.client.get("/predictions", query_string={"action": action}).status_code, 200)

    def test_all_posts_enforce_csrf_without_writes_or_fetches(self):
        self.login()
        for path in ("log", "resolve", "scan-polymarket"):
            for data in ({}, {"csrf": "wrong"}):
                self.assertEqual(self.client.post("/predictions/" + path, data=data).status_code, 400)
        self.assertEqual(self.count("prediction"), 0)
        self.assertEqual(self.count("resolution"), 0)
        self.fetcher.assert_not_called()

    def test_missing_rules_refuses_bet_and_flashes_reason(self):
        self.login()
        self.assertEqual(self.log().status_code, 302)
        html = self.html()
        self.assertIn("Prediction not saved", html)
        self.assertIn("venue rules missing or stale", html)
        self.assertEqual(self.count("prediction"), 0)

    def test_fresh_rule_sheet_allows_log_and_displays_units_and_status(self):
        self.login()
        self.save_rules()
        with patch("dashboard._after_write", wraps=dashboard._after_write) as after:
            self.assertEqual(self.log().status_code, 302)
            after.assert_called_once_with()
        html = self.html()
        for text in ("weather-student", "station-day", "70.0%", "60.0¢", "2.0¢", "+8.0%",
                     "$5.00", ">OK</span>", "Pending", "An offline forecast", "No bet was placed."):
            self.assertIn(text, html)
        row = predictions.list_predictions(self.conn)[0]
        self.assertIn(dashboard._to_la(row["ts"]), html)
        self.assertEqual(self.count("prediction"), 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 0)

    def test_current_rule_badge_becomes_stale_and_blocks_more_bets(self):
        self.login()
        self.save_rules()
        self.log()
        stale = (datetime.now(timezone.utc).date() - timedelta(days=31)).isoformat()
        self.save_rules(rules_checked_on=stale)
        self.log(event_id="second-event")
        self.assertIn(">STALE</span>", self.html())
        self.assertEqual(self.count("prediction"), 1)

    def test_pass_without_probability_needs_no_rules_or_fake_calibration(self):
        self.login()
        self.log(action="pass", prob="", stake_cents="0", fee_est="0")
        html = self.html()
        self.assertIn(">MISSING</span>", html)
        self.assertIn(">none</em>", html)
        self.resolve()
        self.assertEqual(predictions.calibration_stats(self.conn)["n_predictions"], 0)
        self.assertEqual(predictions.calibration_stats(self.conn)["n_independent_events"], 0)

    def test_resolve_updates_brier_event_count_and_after_fee_pnl(self):
        self.login()
        self.save_rules()
        self.log()
        self.assertIn("0 of 30 needed", self.html())
        with patch("dashboard._after_write", wraps=dashboard._after_write) as after:
            self.assertEqual(self.resolve().status_code, 302)
            after.assert_called_once_with()
        html = self.html()
        for text in ("Won", "1 of 30 needed", "0.0900", "+$3.31", "insufficient data"):
            self.assertIn(text, html)
        self.assertEqual(self.count("resolution"), 1)

    def test_latest_resolution_supersedes_without_double_counting(self):
        self.login()
        self.save_rules()
        self.log()
        self.resolve()
        self.resolve(winning_outcome="No")
        html = self.html()
        for text in ("Lost", "0.4900", "-$5.02", "1 of 30 needed"):
            self.assertIn(text, html)
        self.assertEqual(predictions.calibration_stats(self.conn)["n_independent_events"], 1)
        self.assertEqual(self.count("resolution"), 2)  # append-only corrections

    def test_cross_platform_event_cap_refusal_is_flashed(self):
        self.login()
        self.save_rules()
        self.save_rules(platform="polymarket_us")
        self.log(stake_cents="600")
        self.log(platform="polymarket_us", stake_cents="600")
        self.assertIn("cross-platform cap", self.html())
        self.assertEqual(self.count("prediction"), 1)

    def test_invalid_inputs_refused_without_500_or_partial_records(self):
        self.login()
        self.save_rules()
        for change in (dict(prob="nan"), dict(prob="1.1"), dict(market_ask="inf"),
                       dict(stake_cents="1.5"), dict(stake_cents="-1"),
                       dict(max_event_stake_cents="-1"), dict(fee_est="oops"),
                       dict(action="trade"), dict(event_id="")):
            with self.subTest(change=change):
                self.assertEqual(self.log(**change).status_code, 302)
                self.assertIn("not saved", self.html())
        self.assertEqual(self.count("prediction"), 0)
        self.assertEqual(self.resolve(winning_outcome="").status_code, 302)
        self.assertIn("Resolution not saved", self.html())
        self.assertEqual(self.count("resolution"), 0)

    def test_students_and_actions_filter_without_losing_known_students(self):
        self.login()
        self.save_rules()
        self.log(reasoning="only-bet-reason")
        self.log(event_id="other", student="second-student", action="pass", stake_cents="0",
                 fee_est="0", reasoning="only-pass-reason")
        html = self.html("?student=second-student&action=pass")
        self.assertIn("only-pass-reason", html)
        self.assertNotIn("only-bet-reason", html)
        self.assertIn('<option value="weather-student"', html)
        self.assertIn('<option value="second-student" selected>', html)
        self.assertEqual(len(predictions.list_predictions(self.conn, student="weather-student", action="bet")), 1)
        with self.assertRaises(ValueError):
            predictions.list_predictions(self.conn, action="trade")

    def test_predictions_are_newest_first_and_resolution_is_platform_specific(self):
        self.login()
        for event, stamp, platform in (("older", "2026-12-01T00:00:00Z", "kalshi"),
                                       ("newer", "2026-12-02T00:00:00Z", "polymarket_us")):
            predictions.log_prediction(self.conn, event_id=event, student="student", platform=platform,
                                       market_type="weather_high", outcome_label="Yes", prob=.7,
                                       market_ask=.6, action="pass", now=stamp)
        predictions.resolve_event(self.conn, event_id="newer", platform="kalshi", winning_outcome="Yes")
        rows = predictions.list_predictions(self.conn)
        self.assertEqual([r["event_id"] for r in rows], ["newer", "older"])
        self.assertEqual(rows[0]["status"], "Pending")
        html = self.html()
        self.assertLess(html.index("Event newer"), html.index("Event older"))

    def test_predictions_and_student_text_are_escaped(self):
        self.login()
        self.log(event_id="<script>badEvent()</script>", student="<img src=x onerror=badStudent()>",
                 action="pass", stake_cents="0", fee_est="0", reasoning="<script>badReason()</script>")
        html = self.html()
        for raw in ("<script>badEvent()", "<img src=x", "<script>badReason()"):
            self.assertNotIn(raw, html)
        self.assertIn("&lt;script&gt;badReason()", html)
        self.assertIn("&lt;img src=x", html)

    def test_scan_uses_injected_us_fetcher_and_caches_without_ledger_writes(self):
        self.login()
        self.fetcher.return_value = [
            dict(ticker="US-OFFLINE", title="<script>badAPI()</script>", yes_ask=.61, no_ask=.41,
                 close_time="2026-12-01T18:00:00+01:00")]
        self.assertEqual(self.client.post("/predictions/scan-polymarket", data={"csrf": self.csrf}).status_code, 302)
        self.fetcher.assert_called_once_with(us=True)
        html = self.html()
        for text in ("US-OFFLINE", "&lt;script&gt;badAPI()", "61.0¢", "41.0¢", "Dec 01 09:00"):
            self.assertIn(text, html)
        self.assertNotIn("<script>badAPI()", html)
        self.html()
        self.fetcher.assert_called_once()
        self.assertEqual(self.count("prediction"), 0)
        self.assertEqual(self.count("resolution"), 0)
        with self.client.session_transaction() as session:
            self.assertEqual(session["poly_scan"][0]["close_time"], "2026-12-01T17:00:00Z")

    def test_scan_caps_at_fifteen_and_keeps_session_cookie_small(self):
        self.login()
        self.fetcher.return_value = [dict(ticker=f"MARKET-{i}", title=f"Market {i}", yes_ask=.5,
                                          no_ask=.5, close_time=None) for i in range(25)]
        response = self.client.post("/predictions/scan-polymarket", data={"csrf": self.csrf})
        with self.client.session_transaction() as session:
            self.assertEqual(len(session["poly_scan"]), 15)
        self.assertLess(len(response.headers["Set-Cookie"].encode()), 4093)
        self.fetcher.return_value = [dict(ticker=secrets.token_hex(100), title=secrets.token_hex(300))
                                    for _ in range(25)]
        response = self.client.post("/predictions/scan-polymarket", data={"csrf": self.csrf})
        with self.client.session_transaction() as session:
            self.assertLessEqual(len(session["poly_scan"]), 15)
            self.assertTrue(all(len(r["ticker"]) <= 80 and len(r["title"]) <= 180 for r in session["poly_scan"]))
        self.assertLess(len(response.headers["Set-Cookie"].encode()), 4093)

    def test_missing_asks_are_unavailable_not_invented_prices(self):
        self.login()
        self.fetcher.return_value = [dict(ticker="UNKNOWN", title="Missing executable asks",
                                          yes_ask=None, no_ask=float("nan"), close_time="bad time")]
        self.client.post("/predictions/scan-polymarket", data={"csrf": self.csrf})
        html = self.html()
        self.assertIn("Missing executable asks", html)
        self.assertGreaterEqual(html.count("Unavailable"), 3)

    def test_scan_failures_are_generic_and_keep_last_good_scan(self):
        self.login()
        self.fetcher.return_value = [dict(ticker="PREVIOUS", title="Last good snapshot")]
        self.client.post("/predictions/scan-polymarket", data={"csrf": self.csrf})
        self.fetcher.side_effect = RuntimeError("token=never-display-this")
        self.assertEqual(self.client.post("/predictions/scan-polymarket", data={"csrf": self.csrf}).status_code, 302)
        html = self.html()
        self.assertIn("scan unavailable", html)
        self.assertIn("PREVIOUS", html)
        self.assertNotIn("never-display-this", html)

    def test_get_never_scans_and_distinguishes_initial_from_empty_scan(self):
        self.login()
        self.assertIn("No scan yet", self.html())
        self.fetcher.assert_not_called()
        self.client.post("/predictions/scan-polymarket", data={"csrf": self.csrf})
        self.assertIn("scan returned no markets", self.html())

    def test_default_fetcher_is_public_us_reader_not_a_trading_client(self):
        app = dashboard.create_app(self.db, ".", ".", token="offline-token", secret="offline-secret")
        client = app.test_client()
        client.post("/login", data={"token": "offline-token"})
        with client.session_transaction() as session:
            csrf = session["csrf"]
        with patch("pred_venues.fetch_polymarket_markets", return_value=[]) as fetcher:
            self.assertEqual(client.post("/predictions/scan-polymarket", data={"csrf": csrf}).status_code, 302)
            fetcher.assert_called_once_with(us=True)

    def test_forms_match_backend_contract_and_keep_csrf(self):
        self.login()
        forms = {f["action"]: f for f in Forms(self.html()).forms if f.get("method") == "post"}
        self.assertEqual(set(forms), {
            "/predictions/log", "/predictions/resolve", "/predictions/scan-polymarket",
            "/predictions/weather-scan", "/predictions/cities",
        })
        for form in forms.values():
            self.assertEqual(form["fields"]["csrf"]["value"], self.csrf)
        self.assertEqual(set(forms["/predictions/log"]["fields"]), {
            "csrf", "event_id", "student", "platform", "market_type", "outcome_label", "prob",
            "market_ask", "fee_est", "action", "stake_cents", "max_event_stake_cents", "reasoning"})
        self.assertEqual(set(forms["/predictions/resolve"]["fields"]),
                         {"csrf", "event_id", "platform", "winning_outcome", "official_value"})

    def test_get_closes_connections_on_success_and_exception(self):
        self.login()
        opened = []
        original = lc.open_db

        def tracking(path):
            connection = MagicMock(wraps=original(path))
            opened.append(connection)
            return connection

        with patch("dashboard.lc.open_db", side_effect=tracking):
            self.html()
            with patch("predictions.list_predictions", side_effect=RuntimeError("offline read failure")):
                with self.assertRaises(RuntimeError):
                    self.client.get("/predictions")
        self.assertTrue(opened)
        for connection in opened:
            connection.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
