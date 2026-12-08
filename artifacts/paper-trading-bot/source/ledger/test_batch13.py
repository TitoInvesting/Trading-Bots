"""Offline tests for Batch 13: Autonomous Polymarket Weather Student.

Zero live network calls. Uses temporary SQLite ledgers, mocked NWS/Open-Meteo/Polymarket/Gemini,
and Flask test clients.
"""
import io
import json
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

import dashboard
import pred_venues
import predictions
import service
import setup_paper as sp
import weather_research as wr


def _json_response(payload):
    raw = json.dumps(payload).encode("utf-8")

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return raw

    return _Resp()


def _set_poly_rules(conn, market_type="weather_high", checked_on="2026-12-06", platform="polymarket_us"):
    return predictions.set_venue_rules(
        conn,
        platform=platform,
        market_type=market_type,
        settlement_source="NWS official daily climate report",
        cutoff_rule="Local midnight station cutoff",
        tie_rule="Official rounded integer F",
        fee_formula="0.00 maker / verified taker",
        eligibility_note="Paper advisory only",
        rules_checked_on=checked_on,
        now="2026-12-07T02:00:00Z",
    )


class WeatherResearchUnitTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, LEDGER_BACKEND="sqlite", DASH_TOTP_SECRET="")
        env.start()
        self.addCleanup(env.stop)
        net = patch("urllib.request.urlopen", side_effect=AssertionError("No live network in Batch 13 tests"))
        net.start()
        self.addCleanup(net.stop)
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.db_path = os.path.join(self.tmpdir.name, "ledger.db")
        self.conn = sp.init_db(self.db_path)
        self.addCleanup(self.conn.close)

    def test_cities_start_empty_and_save_disable_append_only(self):
        self.assertEqual(wr.list_weather_cities(self.conn), [])
        self.assertEqual(wr.list_weather_cities(self.conn, active_only=False), [])

        with self.assertRaises(ValueError):
            wr.save_weather_city(self.conn, city_name="", station_id="KNYC", lat=40.7, lon=-73.9)
        with self.assertRaises(ValueError):
            wr.save_weather_city(self.conn, city_name="NYC", station_id="KNYC", lat=95.0, lon=-73.9)
        with self.assertRaises(ValueError):
            wr.save_weather_city(self.conn, city_name="NYC", station_id="KNYC", lat=40.7, lon=-73.9, metrics=("precip",))

        wr.save_weather_city(
            self.conn,
            city_name="New York City",
            station_id="knyc",
            lat=40.7829,
            lon=-73.9654,
            metrics=("high", "low"),
            window_pt="19:00-20:00",
            polymarket_query="NYC",
            now="2026-12-07T01:00:00Z",
        )
        active = wr.list_weather_cities(self.conn, active_only=True)
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0]["station_id"], "KNYC")
        self.assertEqual(active[0]["metrics"], ["high", "low"])

        wr.save_weather_city(
            self.conn,
            city_name="New York City",
            station_id="KNYC",
            lat=40.7829,
            lon=-73.9654,
            metrics=("high", "low"),
            active=False,
            now="2026-12-07T01:05:00Z",
        )
        self.assertEqual(wr.list_weather_cities(self.conn, active_only=True), [])
        all_cities = wr.list_weather_cities(self.conn, active_only=False)
        self.assertEqual(len(all_cities), 1)
        self.assertFalse(all_cities[0]["active"])

        # Append-only verification: both config_change rows exist in log_events.
        count = self.conn.execute(
            "SELECT COUNT(*) FROM log_events WHERE actor = 'weather_cities' AND kind = 'config_change'"
        ).fetchone()[0]
        self.assertEqual(count, 2)

    def test_parse_temp_bucket_all_formats_and_rejects_garbage(self):
        self.assertEqual(wr.parse_temp_bucket("64-65°F"), ("64-65°F", 64.0, 66.0))
        self.assertEqual(wr.parse_temp_bucket("64°F to 65°F"), ("64°F to 65°F", 64.0, 66.0))
        self.assertEqual(wr.parse_temp_bucket("66°F or higher"), ("66°F or higher", 66.0, None))
        self.assertEqual(wr.parse_temp_bucket("66°F+"), ("66°F+", 66.0, None))
        self.assertEqual(wr.parse_temp_bucket("Above 65°F"), ("Above 65°F", 66.0, None))
        self.assertEqual(wr.parse_temp_bucket("59°F or below"), ("59°F or below", None, 60.0))
        self.assertEqual(wr.parse_temp_bucket("Below 60°F"), ("Below 60°F", None, 60.0))
        self.assertEqual(wr.parse_temp_bucket("65°F"), ("65°F", 65.0, 66.0))

        for bad in ("", "   ", None, "Yes", "Rainy day", "Will BTC hit 100k?", "50-60% chance", "65-64°F",
                    "0.5 inches or more", "1.25 in or below", "Lakers +5"):
            self.assertIsNone(wr.parse_temp_bucket(bad), f"Expected None for {bad!r}")

    def test_parse_temp_bucket_polymarket_us_unitless_labels(self):
        self.assertEqual(wr.parse_temp_bucket("57 or below"), ("57 or below", None, 58.0))
        self.assertEqual(wr.parse_temp_bucket("57 or lower"), ("57 or lower", None, 58.0))
        self.assertEqual(wr.parse_temp_bucket("below 58"), ("below 58", None, 58.0))
        self.assertEqual(wr.parse_temp_bucket("under 58"), ("under 58", None, 58.0))
        self.assertEqual(wr.parse_temp_bucket("<= 57"), ("<= 57", None, 58.0))
        self.assertEqual(wr.parse_temp_bucket("58 to 59"), ("58 to 59", 58.0, 60.0))
        self.assertEqual(wr.parse_temp_bucket("58-59"), ("58-59", 58.0, 60.0))
        self.assertEqual(wr.parse_temp_bucket("66 or higher"), ("66 or higher", 66.0, None))
        self.assertEqual(wr.parse_temp_bucket("66 or above"), ("66 or above", 66.0, None))
        self.assertEqual(wr.parse_temp_bucket("66+"), ("66+", 66.0, None))
        self.assertEqual(wr.parse_temp_bucket("above 65"), ("above 65", 66.0, None))
        self.assertEqual(wr.parse_temp_bucket(">= 66"), (">= 66", 66.0, None))
        self.assertEqual(wr.parse_temp_bucket("65"), ("65", 65.0, 66.0))

    def test_polymarket_us_taker_fee_and_climate_events_reader(self):
        self.assertEqual(pred_venues.polymarket_us_taker_fee(0.5), 0.0275)
        self.assertEqual(pred_venues.polymarket_us_taker_fee(0.0), 0.0)
        self.assertEqual(pred_venues.polymarket_us_taker_fee(1.0), 0.0)

        climate_payload = {
            "events": [
                {
                    "slug": "rain-sfo-2026-12-09",
                    "title": "San Francisco rain Dec 9",
                    "active": True,
                    "closed": False,
                    "endDate": "2026-12-10T07:59:00Z",
                    "markets": [
                        {"slug": "rain-sfo-05", "title": "0.5 inches or more",
                         "marketSides": [{"description": "Yes", "long": True, "price": "0.30"}]},
                    ],
                },
                {
                    "slug": "nba-lal-bos-2026-12-09",
                    "title": "Lakers vs Celtics",
                    "active": True,
                    "closed": False,
                    "endDate": "2026-12-10T03:00:00Z",
                    "markets": [
                        {"slug": "nba-lal", "title": "Lakers",
                         "marketSides": [{"description": "Yes", "long": True, "price": "0.52"}]},
                    ],
                },
                {
                    "slug": "temp-sfohigh-2026-12-09",
                    "title": "San Francisco High Temperature Dec 9",
                    "active": True,
                    "closed": False,
                    "endDate": "2026-12-10T07:59:00Z",
                    "markets": [
                        {
                            "slug": "temp-sfohigh-2026-12-09-57-below",
                            "title": "57 or below",
                            "marketSides": [
                                {"description": "Yes", "long": True, "quote": {"value": "0.35"}, "price": "0.15"},
                                {"description": "No", "long": False, "price": "0.84"},
                            ],
                        },
                        {
                            "slug": "temp-sfohigh-2026-12-09-58-59",
                            "title": "58 to 59",
                            "marketSides": [
                                {"description": "Yes", "long": True, "price": "0.24"},
                                {"description": "No", "long": False, "quote": {"value": "0.78"}},
                            ],
                        },
                        {
                            "slug": "temp-sfohigh-2026-12-09-66-higher",
                            "title": "66 or higher",
                            "marketSides": [
                                {"description": "Yes", "long": True, "price": "0.12"},
                                {"description": "No", "long": False, "price": "0.90"},
                            ],
                        },
                    ],
                },
                {
                    "slug": "temp-nychigh-2026-12-07",
                    "title": "New York High Temperature Dec 7",
                    "active": True,
                    "closed": False,
                    "endDate": "2026-12-08T04:59:00Z",
                    "markets": [
                        {
                            "slug": "temp-nychigh-2026-12-07-66-higher",
                            "title": "66 or higher",
                            "marketSides": [
                                {"description": "Yes", "long": True, "price": "0.40"},
                                {"description": "No", "long": False, "price": "0.62"},
                            ],
                        },
                    ],
                },
            ]
        }

        def fake_opener(req, timeout=15):
            self.assertEqual(
                req.full_url,
                "https://gateway.polymarket.us/v1/events?active=true&closed=false&limit=100&categories=climate",
            )
            return _json_response(climate_payload)

        sfo = pred_venues.fetch_polymarket_weather_markets(
            station_id="KSFO", metric="high", target_date="2026-12-09", opener=fake_opener
        )
        self.assertEqual(len(sfo), 3)
        self.assertEqual([m["title"] for m in sfo], ["57 or below", "58 to 59", "66 or higher"])
        # Prefers quote.value over price when present, falls back to price
        self.assertEqual(sfo[0]["yes_ask"], 0.35)
        self.assertEqual(sfo[0]["no_ask"], 0.84)
        self.assertEqual(sfo[1]["yes_ask"], 0.24)
        self.assertEqual(sfo[1]["no_ask"], 0.78)
        self.assertEqual(sfo[0]["close_time"], "2026-12-10T07:59:00Z")
        self.assertTrue(all(m["platform"] == "polymarket_us" for m in sfo))

        # Verify rain & sports events are excluded even when querying broadly
        all_temp = pred_venues.fetch_polymarket_weather_markets(opener=fake_opener)
        self.assertTrue(all(m["ticker"].startswith("temp-") for m in all_temp))
        self.assertEqual(len(all_temp), 4)

        # End-to-end run_weather_cycle with default poly_fetcher=None uses fetch_polymarket_weather_markets + taker fee
        wr.save_weather_city(
            self.conn,
            city_name="San Francisco",
            station_id="KSFO",
            lat=37.6213,
            lon=-122.3790,
            metrics=("high",),
            window_pt="19:00-20:00",
            now="2026-12-07T01:00:00Z",
        )
        _set_poly_rules(self.conn, market_type="weather_high", checked_on="2026-12-06")
        with patch("pred_venues.fetch_polymarket_weather_markets", return_value=sfo) as mock_fetch:
            res = wr.run_weather_cycle(
                self.conn,
                target_date="2026-12-09",
                now="2026-12-07T21:00:00Z",
                nws_fetcher=lambda lat, lon, td: {"high": 58.8, "low": 49.0, "afd_text": ""},
                om_fetcher=lambda lat, lon, td: {
                    "gfs_seamless": {"high": 58.6, "low": 49.0},
                    "ecmwf_ifs025": {"high": 59.0, "low": 49.0},
                },
            )
        mock_fetch.assert_called_once_with(
            station_id="KSFO", metric="high", target_date="2026-12-09", query="San Francisco"
        )
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["action"], "bet")
        self.assertEqual(res[0]["outcome_label"], "58 to 59")
        self.assertEqual(res[0]["fee_est"], pred_venues.polymarket_us_taker_fee(0.24))

    def test_combine_forecasts_and_afd_ai_review_clamp_and_fallback(self):
        self.assertIsNone(wr.combine_forecasts({"nws": None, "gfs": float("nan")}))
        tight = wr.combine_forecasts({"nws": 65.0, "gfs": 65.0, "ecmwf": 65.0})
        self.assertEqual(tight["mean_f"], 65.0)
        self.assertEqual(tight["std_f"], 2.0)

        wide = wr.combine_forecasts({"nws": 60.0, "gfs": 66.0, "ecmwf": 72.0})
        self.assertEqual(wide["mean_f"], 66.0)
        self.assertGreater(wide["std_f"], 5.0)

        # Rule-only when client is None
        no_ai = wr.analyze_afd_with_ai("Cloud cover uncertain", mean_f=65.0, std_f=2.0, metric="high", client=None)
        self.assertEqual(no_ai["std_f"], 2.0)
        self.assertIn("rule-only", no_ai["note"])

        # Clamps extreme high delta to +2.0
        high_client = Mock()
        high_client.complete.return_value = ('{"uncertainty_delta_f": 9.5, "note": "Marine layer uncertainty"}', 100, 30)
        res_hi = wr.analyze_afd_with_ai("Marine layer deepening", mean_f=65.0, std_f=2.0, metric="high", client=high_client)
        self.assertEqual(res_hi["std_f"], 4.0)
        self.assertIn("Marine layer", res_hi["note"])
        # Verify prompt wraps AFD in <afd> tags
        sent_prompt = high_client.complete.call_args[0][0]
        self.assertIn("<afd>", sent_prompt)
        self.assertIn("</afd>", sent_prompt)

        # Clamps negative delta to -0.5 and guarantees std_f >= 1.5
        low_client = Mock()
        low_client.complete.return_value = ('{"uncertainty_delta_f": -5.0, "note": "Clear high pressure"}', 100, 30)
        res_lo = wr.analyze_afd_with_ai("Clear skies", mean_f=65.0, std_f=1.7, metric="high", client=low_client)
        self.assertEqual(res_lo["std_f"], 1.5)

        # Falls back cleanly on AI error or bad JSON
        bad_client = Mock()
        bad_client.complete.side_effect = RuntimeError("timeout")
        res_err = wr.analyze_afd_with_ai("Text", mean_f=65.0, std_f=2.4, metric="high", client=bad_client)
        self.assertEqual(res_err["std_f"], 2.4)
        self.assertIn("skipped", res_err["note"])

        bad_json = Mock()
        bad_json.complete.return_value = ("not json at all", 50, 10)
        res_bad = wr.analyze_afd_with_ai("Text", mean_f=65.0, std_f=2.4, metric="high", client=bad_json)
        self.assertEqual(res_bad["std_f"], 2.4)
        self.assertIn("skipped", res_bad["note"])

    def test_keyless_fetchers_with_mocked_opener(self):
        def fake_opener(req, timeout=15):
            url = req.full_url
            if "/points/" in url:
                self.assertEqual(req.get_header("User-agent"), "trading-bots-weather/0.1")
                return _json_response({
                    "properties": {
                        "forecast": "https://api.weather.gov/gridpoints/OKX/33,37/forecast",
                        "gridId": "OKX",
                    }
                })
            if "/gridpoints/" in url:
                return _json_response({
                    "properties": {
                        "periods": [
                            {"startTime": "2026-12-08T06:00:00-05:00", "isDaytime": True,
                             "temperature": 65, "temperatureUnit": "F",
                             "shortForecast": "Sunny", "detailedForecast": "Sunny with light winds."},
                            {"startTime": "2026-12-08T18:00:00-05:00", "isDaytime": False,
                             "temperature": 48, "temperatureUnit": "F", "shortForecast": "Clear"},
                        ]
                    }
                })
            if "/products/types/AFD/" in url:
                return _json_response({"@graph": [{"@id": "https://api.weather.gov/products/AFD1"}]})
            if "/products/AFD1" in url:
                return _json_response({"productText": "AFD discussion text " * 200})
            if "open-meteo.com" in url:
                if "gfs_seamless" in url:
                    return _json_response({
                        "daily": {"time": ["2026-12-08"], "temperature_2m_max": [64.5], "temperature_2m_min": [47.2]}
                    })
                return _json_response({
                    "daily": {"time": ["2026-12-08"], "temperature_2m_max": [65.5], "temperature_2m_min": [48.1]}
                })
            raise AssertionError(f"Unexpected URL: {url}")

        nws = wr.fetch_nws_forecast(40.7829, -73.9654, target_date="2026-12-08", opener=fake_opener)
        self.assertEqual(nws["high"], 65.0)
        self.assertEqual(nws["low"], 48.0)
        self.assertLessEqual(len(nws["afd_text"]), 2500)

        om = wr.fetch_open_meteo_models(40.7829, -73.9654, "2026-12-08", opener=fake_opener)
        self.assertEqual(om["gfs_seamless"]["high"], 64.5)
        self.assertEqual(om["ecmwf_ifs025"]["low"], 48.1)

    def test_run_weather_cycle_rules_gate_bet_idempotency_and_high_low_separation(self):
        wr.save_weather_city(
            self.conn,
            city_name="New York City",
            station_id="KNYC",
            lat=40.7829,
            lon=-73.9654,
            metrics=("high", "low"),
            window_pt="19:00-20:00",
            polymarket_query="NYC",
            now="2026-12-07T01:00:00Z",
        )
        nws_mock = Mock(return_value={"high": 65.0, "low": 45.0, "afd_text": "Dry air mass."})
        om_mock = Mock(return_value={
            "gfs_seamless": {"high": 65.0, "low": 45.0},
            "ecmwf_ifs025": {"high": 65.0, "low": 45.0},
        })
        poly_mock = Mock(return_value=[
            {"title": "NYC highest temp 64-65°F", "outcome_label": "64-65°F", "yes_ask": 0.22,
             "fee_est": 0.01, "close_time": "2026-12-08T05:00:00Z"},
            {"title": "NYC highest temp 66°F or higher", "outcome_label": "66°F or higher", "yes_ask": 0.45,
             "fee_est": 0.01, "close_time": "2026-12-08T05:00:00Z"},
            {"title": "NYC lowest temp 44-45°F", "outcome_label": "44-45°F", "yes_ask": 0.20,
             "fee_est": 0.01, "close_time": "2026-12-08T05:00:00Z"},
        ])

        # 1. Missing Rule Sheet -> fail-closed PASS
        res1 = wr.run_weather_cycle(
            self.conn, target_date="2026-12-08", now="2026-12-07T21:00:00Z",
            nws_fetcher=nws_mock, om_fetcher=om_mock, poly_fetcher=poly_mock,
        )
        self.assertEqual(len(res1), 2)
        self.assertTrue(all(r["action"] == "pass" for r in res1))
        self.assertTrue(all("Rule Sheet" in r["reason"] for r in res1))

        # 2. Stale Rule Sheet (>30 days old) -> still fail-closed PASS
        _set_poly_rules(self.conn, market_type="weather_high", checked_on="2026-10-01")
        res_stale = wr.run_weather_cycle(
            self.conn, target_date="2026-12-08", now="2026-12-07T21:05:00Z",
            nws_fetcher=nws_mock, om_fetcher=om_mock, poly_fetcher=poly_mock, force=True,
        )
        high_stale = next(r for r in res_stale if r["metric"] == "high")
        self.assertEqual(high_stale["action"], "pass")
        self.assertEqual(high_stale["rule_status"], "stale")

        # 3. Fresh Rule Sheet for weather_high ONLY -> high logs BET, low stays PASS (strictly separate)
        _set_poly_rules(self.conn, market_type="weather_high", checked_on="2026-12-06")
        res_bet = wr.run_weather_cycle(
            self.conn, target_date="2026-12-09", now="2026-12-07T21:10:00Z",
            nws_fetcher=nws_mock, om_fetcher=om_mock, poly_fetcher=poly_mock,
        )
        high_r = next(r for r in res_bet if r["metric"] == "high")
        low_r = next(r for r in res_bet if r["metric"] == "low")
        self.assertEqual(high_r["action"], "bet")
        self.assertEqual(high_r["student"], "weather_high_meteorologist")
        self.assertEqual(high_r["outcome_label"], "64-65°F")
        self.assertGreater(high_r["net_edge"], 0.04)
        self.assertEqual(high_r["when_to_bet"], "19:00-20:00")
        self.assertEqual(high_r["close_time"], "2026-12-08T05:00:00Z")
        self.assertEqual(high_r["mean_f"], 65.0)
        self.assertEqual(low_r["action"], "pass")
        self.assertEqual(low_r["student"], "weather_low_meteorologist")

        # 4. Idempotency: second run for same target_date skips without duplicating predictions
        before_count = len(predictions.list_predictions(self.conn))
        res_dup = wr.run_weather_cycle(
            self.conn, target_date="2026-12-09", now="2026-12-07T21:30:00Z",
            nws_fetcher=nws_mock, om_fetcher=om_mock, poly_fetcher=poly_mock,
        )
        self.assertEqual(len(res_dup), 2)
        self.assertTrue(all(r["action"] == "skipped" for r in res_dup))
        self.assertEqual(len(predictions.list_predictions(self.conn)), before_count)

    def test_unified_runner_isolates_weather_error_from_futures_crypto(self):
        sub = Mock()
        sub.cycles = 0
        sub._cycle.return_value = {"action": "hold"}
        hb = os.path.join(self.tmpdir.name, "hb.json")
        failing_weather = Mock(side_effect=RuntimeError("nws 503"))
        runner = service.UnifiedPaperRunner(
            self.conn, {"crypto": sub}, heartbeat_path=hb,
            weather_interval_seconds=1800, weather_clock=lambda: 100.0,
            weather_runner=failing_weather,
        )
        res = runner.cycle()
        self.assertEqual(res["runners"]["crypto"], {"action": "hold"})
        self.assertIn("error", res["runners"]["weather"])
        self.assertTrue(os.path.exists(hb))


class WeatherDashboardTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, LEDGER_BACKEND="sqlite", DASH_TOTP_SECRET="")
        env.start()
        self.addCleanup(env.stop)
        net = patch("urllib.request.urlopen", side_effect=AssertionError("No live network in Batch 13 dashboard tests"))
        net.start()
        self.addCleanup(net.stop)
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.db_path = os.path.join(self.tmpdir.name, "dash.db")
        self.conn = sp.init_db(self.db_path)
        self.addCleanup(self.conn.close)
        sp.create_paper_account(self.conn)
        self.sync_mock = Mock()

        def fake_weather_runner(conn):
            return wr.run_weather_cycle(
                conn,
                target_date="2026-12-08",
                now="2026-12-07T21:00:00Z",
                nws_fetcher=lambda lat, lon, td: {"high": 65.0, "low": 46.0, "afd_text": "Stable ridge."},
                om_fetcher=lambda lat, lon, td: {
                    "gfs_seamless": {"high": 65.0, "low": 46.0},
                    "ecmwf_ifs025": {"high": 65.0, "low": 46.0},
                },
                poly_fetcher=lambda query: [
                    {"title": "NYC highest temp 64-65°F", "outcome_label": "64-65°F",
                     "yes_ask": 0.20, "fee_est": 0.01, "close_time": "2026-12-08T05:00:00Z"},
                ],
                force=True,
            )

        self.app = dashboard.create_app(
            self.db_path,
            os.path.join(os.path.dirname(__file__), "research_notes"),
            os.path.join(self.tmpdir.name, "heartbeat.json"),
            token="test-token",
            secret="test-secret",
            sync_fn=self.sync_mock,
            weather_runner=fake_weather_runner,
        )
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def _login(self):
        resp = self.client.post("/login", data={"token": "test-token"})
        self.assertEqual(resp.status_code, 302)
        with self.client.session_transaction() as sess:
            return sess["csrf"]

    def test_csrf_enforced_and_weather_cities_and_scan_render_cleanly(self):
        # Unauthenticated blocked
        self.assertEqual(self.client.post("/predictions/cities", data={"csrf": "bad"}).location, "/login")
        self.assertEqual(self.client.post("/predictions/weather-scan", data={"csrf": "bad"}).location, "/login")

        csrf = self._login()

        # Bad CSRF rejected (400)
        self.assertEqual(self.client.post("/predictions/cities", data={"csrf": "wrong"}).status_code, 400)
        self.assertEqual(self.client.post("/predictions/weather-scan", data={"csrf": "wrong"}).status_code, 400)

        # Add a fresh Rule Sheet for polymarket_us weather_high
        _set_poly_rules(self.conn, market_type="weather_high", checked_on="2026-12-06")

        # Add NYC via POST /predictions/cities
        r_city = self.client.post(
            "/predictions/cities",
            data={
                "csrf": csrf,
                "city_name": "New York City",
                "station_id": "KNYC",
                "lat": "40.7829",
                "lon": "-73.9654",
                "metrics": ["high"],
                "window_pt": "19:00-20:00",
                "polymarket_query": "NYC",
                "active": "1",
            },
        )
        self.assertEqual(r_city.status_code, 302)
        self.assertGreaterEqual(self.sync_mock.call_count, 1)

        # Trigger scan via POST /predictions/weather-scan
        r_scan = self.client.post("/predictions/weather-scan", data={"csrf": csrf})
        self.assertEqual(r_scan.status_code, 302)
        self.assertGreaterEqual(self.sync_mock.call_count, 2)

        # Render /predictions and verify WHEN, WHAT, Rule Sheet badge, and Research Details
        page = self.client.get("/predictions")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("Weather: When &amp; What to Bet (Polymarket Only)", html)
        self.assertIn("New York City (KNYC)", html)
        self.assertIn("19:00-20:00 PT", html)
        self.assertIn("WHAT to bet: 64-65°F", html)
        self.assertIn("Research Details", html)
        self.assertIn("65.0°F", html)
        self.assertIn("badge b-ok", html)
        self.assertIn(">Remove</button>", html)


if __name__ == "__main__":
    unittest.main()
