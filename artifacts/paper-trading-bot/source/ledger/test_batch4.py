"""Batch 4: all market responses mocked, seeded forecasts, temporary ledgers only."""
import contextlib
import io
import json
import math
import os
import sqlite3
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import knowledge
import pred_report
import pred_students as students
import pred_venues as venues
import predictions
import service
import setup_paper as sp

NOW = "2026-12-01T15:00:00Z"
BUCKETS = [("below", None, 70), ("above", 70, None)]
NOTE_DIR = os.path.join(os.path.dirname(__file__), "research_notes")


def opener_for(payload):
    response = io.BytesIO(json.dumps(payload).encode())
    return Mock(return_value=response)


def quote(platform="kalshi", market_type="weather_high", ask=.1, fee_est=.02, label="above"):
    return dict(platform=platform, market_type=market_type, ask=ask, fee_est=fee_est, outcome_label=label)


def rules(conn, platform="kalshi", market_type="weather_high", checked="2026-12-01"):
    return predictions.set_venue_rules(
        conn, platform=platform, market_type=market_type, settlement_source="Owner-confirmed source",
        cutoff_rule="Owner-confirmed cutoff", tie_rule="Owner-confirmed tie",
        fee_formula="Owner-confirmed per-contract fee", eligibility_note="Shadow only",
        rules_checked_on=checked, now=NOW)


def btc_bars(count=30):
    start = datetime(2026, 12, 1, 14, 30, tzinfo=timezone.utc)
    prices = [100_000 + 20 * math.sin(i) for i in range(count)]
    return [dict(ts=(start + timedelta(minutes=i)).isoformat(), o=p, h=p+1, l=p-1, c=p)
            for i, p in enumerate(prices)]


class VenueTests(unittest.TestCase):
    def test_parse_prices_safe_and_finite(self):
        for value, expected in [("0.5600", .56), (.56, .56), (0, 0), (1, 1), (" 0.56 ", .56)]:
            self.assertEqual(venues.parse_price(value), expected)
        for value in (None, True, {}, [], "bad", "", "-.1", "1.01", float("inf"), "NaN", 10**400):
            with self.subTest(value=str(value)[:15]):
                self.assertIsNone(venues.parse_price(value))

    def test_kalshi_dollar_fields_query_and_get_only(self):
        opener = opener_for({"markets": [
            dict(ticker="WEATHER-X", title="High above 70", status="open",
                 yes_ask_dollars="0.5600", no_ask_dollars="0.4700",
                 yes_bid_dollars="0.5300", no_bid_dollars="0.4400", close_time=NOW),
            dict(status="settled")]})
        rows = venues.fetch_kalshi_markets("A&B /", opener=opener, timeout=3)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0], dict(platform="kalshi", ticker="WEATHER-X", title="High above 70",
                                     yes_ask=.56, no_ask=.47, yes_bid=.53, no_bid=.44, close_time=NOW))
        req = opener.call_args.args[0]
        self.assertEqual(req.get_method(), "GET")
        self.assertIsNone(req.data)
        self.assertIn("series_ticker=A%26B+%2F&status=open", req.full_url)
        self.assertNotIn("Authorization", req.headers)
        self.assertEqual(opener.call_args.kwargs["timeout"], 3)

    def test_kalshi_legacy_cents_and_invalid_prices_remain_missing(self):
        row = venues.fetch_kalshi_markets("X", opener=opener_for({"markets": [
            dict(yes_ask=56, no_ask="0.4700", yes_bid_dollars="nan", no_bid=-2)]}))[0]
        self.assertEqual((row["yes_ask"], row["no_ask"]), (.56, .47))
        self.assertIsNone(row["yes_bid"])
        self.assertIsNone(row["no_bid"])

    def test_polymarket_gamma_prices_and_case_insensitive_filter(self):
        opener = opener_for([
            dict(slug="btc-up", question="BTC Above?", bestAsk=.55, bestBid=.52, endDate=NOW),
            dict(slug="other", question="Weather", bestAsk=.2),
            dict(slug="btc-closed", closed=True)])
        rows = venues.fetch_polymarket_markets(us=False, query="BTC", opener=opener)
        self.assertEqual(rows, [dict(platform="polymarket", ticker="btc-up", title="BTC Above?",
                                    yes_ask=.55, no_ask=.48, close_time=NOW)])
        self.assertIn("gamma-api.polymarket.com/markets?active=true&closed=false",
                      opener.call_args.args[0].full_url)

    def test_polymarket_us_amount_objects_use_public_versioned_get(self):
        opener = opener_for({"markets": [
            dict(id="12", title="BTC", bestAskQuote={"value": "0.5600", "currency": "USD"},
                 bestBidQuote={"value": ".51", "currency": "USD"}, endDate=NOW)]})
        row = venues.fetch_polymarket_markets(opener=opener)[0]
        self.assertEqual(row["platform"], "polymarket_us")
        self.assertEqual((row["yes_ask"], row["no_ask"]), (.56, .49))
        self.assertIn("gateway.polymarket.us/v1/markets", opener.call_args.args[0].full_url)
        self.assertEqual(opener.call_args.args[0].get_method(), "GET")
        self.assertIsNone(opener.call_args.args[0].data)

    def test_polymarket_display_prices_not_invented_as_executable_asks(self):
        rows = venues.fetch_polymarket_markets(opener=opener_for({"markets": [
            dict(slug="a", outcomePrices='["0.7","0.3"]',
                 marketSides=[dict(price=".7", long=True), dict(price=".3", long=False)]),
            dict(slug="b", bestAskQuote={"value": ".4", "currency": "EUR"})]}))
        for row in rows:
            self.assertIsNone(row["yes_ask"])
            self.assertIsNone(row["no_ask"])

    def test_public_reader_errors_do_not_become_empty_success(self):
        with self.assertRaises(ValueError):
            venues.fetch_kalshi_markets("", opener=Mock())
        with self.assertRaises(ValueError):
            venues.fetch_kalshi_markets("X", opener=opener_for({"error": "rate limited"}))
        with self.assertRaises(ValueError):
            venues.fetch_polymarket_markets(opener=opener_for({"markets": [None]}))
        opener = Mock(side_effect=urllib.error.URLError("offline"))
        with self.assertRaises(urllib.error.URLError):
            venues.fetch_polymarket_markets(opener=opener)
        with self.assertRaises(ValueError):
            venues.fetch_polymarket_markets(timeout=0, opener=opener)

    def test_fee_formula_is_estimate_and_router_uses_explicit_owner_fee(self):
        self.assertEqual(venues.kalshi_taker_fee(.56), .02)
        self.assertEqual(venues.kalshi_taker_fee(0), 0)
        self.assertEqual(venues.kalshi_taker_fee(1), 0)
        with self.assertRaises(ValueError):
            venues.kalshi_taker_fee("nan")
        self.assertEqual(venues.best_venue(.7, [quote(fee_est=.04)])["best"]["fee_est"], .04)

    def test_best_after_fee_edge_and_manual_robinhood(self):
        quotes = [quote(ask=.4, fee_est=.15), quote("polymarket_us", ask=.45, fee_est=.01),
                  quote("robinhood", ask=.42, fee_est=.08)]
        untouched = json.dumps(quotes)
        result = venues.best_venue(.6, quotes)
        self.assertEqual(result["best"]["platform"], "polymarket_us")
        self.assertAlmostEqual(result["best"]["net_cost"], .46)
        self.assertEqual([q["platform"] for q in result["ranked"]], ["polymarket_us", "robinhood", "kalshi"])
        self.assertEqual(json.dumps(quotes), untouched)
        self.assertEqual(result["warning"], venues.WARNING)

    def test_fees_erase_edge_cost_one_and_threshold_boundary(self):
        self.assertIsNone(venues.best_venue(.6, [quote(ask=.58, fee_est=.02)])["best"])
        self.assertIsNone(venues.best_venue(1, [quote(ask=.98, fee_est=.02)], min_edge=0)["best"])
        self.assertIsNone(venues.best_venue(.6, [])["best"])
        self.assertIsNone(venues.best_venue(.6, [quote(ask=0, fee_est=0)])["best"])
        self.assertIsNotNone(venues.best_venue(.6, [quote(ask=.55, fee_est=.02)])["best"])

    def test_router_refuses_invalid_or_unknown_fees(self):
        for bad in (quote(ask="nan"), quote(fee_est=-1), quote(fee_est=None),
                    quote(platform=""), quote(fee_est=float("inf"))):
            with self.assertRaises(ValueError):
                venues.best_venue(.7, [bad])


class MonteCarloTests(unittest.TestCase):
    def test_seeded_exhaustive_buckets_sum_to_one(self):
        a = students.mc_bucket_probs(70, 2, BUCKETS)
        self.assertEqual(a, students.mc_bucket_probs(70, 2, BUCKETS))
        self.assertAlmostEqual(sum(a.values()), 1)
        self.assertAlmostEqual(a["above"], .5, delta=.035)
        self.assertNotEqual(a, students.mc_bucket_probs(70, 2, BUCKETS, seed=2))

    def test_threshold_ladders_monotonic_not_normalized(self):
        probs = students.mc_bucket_probs(70, 2, ["above 68", "above 70", "above 72"])
        self.assertGreater(probs["above 68"], probs["above 70"])
        self.assertGreater(probs["above 70"], probs["above 72"])
        self.assertGreater(sum(probs.values()), 1.3)

    def test_exact_boundaries_are_half_open_and_rng_is_local(self):
        rng = Mock()
        rng.gauss.side_effect = [69, 70, 71]
        with patch.object(students.random, "Random", return_value=rng) as factory:
            probs = students.mc_bucket_probs(70, 1, BUCKETS, draws=3, seed=7)
        self.assertEqual(probs, {"below": 1 / 3, "above": 2 / 3})
        factory.assert_called_once_with(7)

    def test_rejects_invalid_distributions_and_bucket_definitions(self):
        for mean, std, buckets, draws in [(70, 0, BUCKETS, 50), (70, -1, BUCKETS, 50),
                                         (float("nan"), 2, BUCKETS, 50), (70, 2, BUCKETS, 0),
                                         (70, 2, [], 50), (70, 2, [("a", 2, 1)], 50),
                                         (70, 2, [("a", None, 1), ("a", 1, None)], 50)]:
            with self.assertRaises(ValueError):
                students.mc_bucket_probs(mean, std, buckets, draws=draws)


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.conn = sp.init_db(":memory:")
        self.addCleanup(self.conn.close)

    def records(self):
        return [r for _, r in predictions._records(self.conn, "predictions")
                if r.get("record_type") == "prediction"]

    def weather(self, student=None, **kwargs):
        values = dict(event_id="weather-event", station="KNYC", mean_f=73, std_f=2, buckets=BUCKETS,
                      quotes=[quote()], stake_cents=100, now=NOW)
        values.update(kwargs)
        return (student or students.MeteorologyStudent(stations=["KNYC"])).evaluate_and_log(self.conn, **values)

    def macro(self, student=None, **kwargs):
        values = dict(event_id="cpi-event", nowcast_mean=73, nowcast_std=2, buckets=BUCKETS,
                      quotes=[quote(market_type="cpi_yoy")], stake_cents=100, now=NOW)
        values.update(kwargs)
        return (student or students.MacroStudent()).evaluate_and_log(self.conn, **values)

    def test_weather_high_low_identities_and_scorecards_separate(self):
        high = students.MeteorologyStudent("high", ["KNYC"])
        low = students.MeteorologyStudent("low", ["KNYC"])
        rules(self.conn)
        rules(self.conn, market_type="weather_low")
        self.weather(high, event_id="daily-high")
        self.weather(low, event_id="daily-low", quotes=[quote(market_type="weather_low")])
        rows = self.records()
        self.assertEqual([r["student"] for r in rows], ["weather_high_meteorologist", "weather_low_meteorologist"])
        self.assertEqual([r["market_type"] for r in rows], ["weather_high", "weather_low"])
        predictions.resolve_event(self.conn, event_id="daily-high", platform="kalshi", winning_outcome="above", now=NOW)
        self.assertEqual(predictions.calibration_stats(self.conn, high.student)["n_predictions"], 1)
        self.assertEqual(predictions.calibration_stats(self.conn, low.student)["n_predictions"], 0)

    def test_weather_rules_missing_stale_and_fresh(self):
        self.weather()
        self.assertEqual(self.records()[-1]["action"], "pass")
        self.assertIn("venue rules missing or stale", self.records()[-1]["reasoning"])
        rules(self.conn, checked="2026-10-01")
        self.weather()
        self.assertEqual(self.records()[-1]["action"], "pass")
        rules(self.conn)
        self.weather()
        self.assertEqual(self.records()[-1]["action"], "bet")
        self.assertIn("cross-platform-prediction-rules", self.records()[-1]["reasoning"])

    def test_weather_unconfigured_station_is_unscored_pass(self):
        bot = students.MeteorologyStudent()
        self.weather(bot)
        self.assertIsNone(self.records()[-1]["prob"])
        self.assertIn("station unconfirmed", self.records()[-1]["reasoning"])
        with self.assertRaises(ValueError):
            bot.forecast_probs("KNYC", 70, 2, BUCKETS)

    def test_probabilities_computed_before_quotes_and_unchanged_by_odds(self):
        bot = students.MeteorologyStudent(stations=["KNYC"])
        trace = []
        forecast = bot.forecast_probs
        route = venues.best_venue
        with patch.object(bot, "forecast_probs", side_effect=lambda *a, **k: (trace.append("forecast"), forecast(*a, **k))[1]), \
             patch.object(venues, "best_venue", side_effect=lambda *a, **k: (trace.append("odds"), route(*a, **k))[1]):
            a = self.weather(bot)
        b = self.weather(bot, quotes=[quote(ask=.95)])
        self.assertEqual(trace, ["forecast", "odds"])
        self.assertEqual(a["probabilities"], b["probabilities"])

    def test_shadow_total_fee_conversion_and_single_strongest_bet(self):
        rules(self.conn)
        self.weather(quotes=[quote(ask=.2, fee_est=.01), quote(ask=.15, fee_est=.01, label="below")],
                     stake_cents=200)
        self.assertEqual(len(self.records()), 1)
        row = self.records()[0]
        self.assertEqual(row["outcome_label"], "above")
        self.assertAlmostEqual(row["fee_est"], .1)  # $2/.20 = 10 contracts at $.01 each.
        predictions.resolve_event(self.conn, event_id="weather-event", platform="kalshi",
                                  winning_outcome="above", now=NOW)
        self.assertAlmostEqual(predictions.calibration_stats(self.conn)["per_platform"]["kalshi"]["paper_pnl_cents"], 790)

    def test_no_edge_pass_commits_no_fee_or_stake(self):
        rules(self.conn)
        self.weather(quotes=[quote(ask=.99, fee_est=.02)])
        row = self.records()[-1]
        self.assertEqual((row["action"], row["stake_cents"], row["fee_est"]), ("pass", 0, 0))

    def test_empty_quotes_pass_still_has_independent_forecast(self):
        self.weather(quotes=[])
        row = self.records()[-1]
        self.assertEqual(row["platform"], "unassigned")
        self.assertEqual(row["action"], "pass")
        self.assertIsNotNone(row["prob"])

    def test_macro_anomaly_never_looks_at_forecast_or_quotes(self):
        class Forbidden:
            def __iter__(self):
                raise AssertionError("must not inspect quotes")
        with patch.object(students, "mc_bucket_probs", side_effect=AssertionError("must not forecast")):
            self.macro(data_anomaly=True, nowcast_mean=None, nowcast_std=None, quotes=Forbidden())
        row = self.records()[-1]
        self.assertEqual(row["action"], "pass")
        self.assertIsNone(row["prob"])
        self.assertTrue(row["reasoning"].startswith("insufficient data: macro data anomaly"))

    def test_macro_bets_and_combined_event_cap_across_venues(self):
        for platform in ("kalshi", "polymarket"):
            rules(self.conn, platform=platform, market_type="cpi_yoy")
        self.macro(stake_cents=60, max_event_stake_cents=100)
        with self.assertRaisesRegex(ValueError, "cross-platform cap"):
            self.macro(quotes=[quote("polymarket", "cpi_yoy")], stake_cents=41, max_event_stake_cents=100)
        self.assertEqual(len(self.records()), 1)
        self.macro(quotes=[quote("polymarket", "cpi_yoy")], stake_cents=40, max_event_stake_cents=100)
        self.assertEqual(sum(r["stake_cents"] for r in self.records()), 100)
        for platform in ("kalshi", "polymarket"):
            predictions.resolve_event(self.conn, event_id="cpi-event", platform=platform, winning_outcome="above", now=NOW)
        self.assertEqual(predictions.calibration_stats(self.conn)["n_independent_events"], 1)

    def test_macro_missing_stale_rules_and_all_supported_identities(self):
        for market in ("cpi_yoy", "jobless_claims", "nfp", "fomc"):
            bot = students.MacroStudent(market)
            self.assertEqual(bot.student, f"macro_{market}_economist")
            result = self.macro(bot, quotes=[quote(market_type=market)])
            self.assertIn("cross-platform-prediction-rules", result["note_ids"])
            self.assertEqual(self.records()[-1]["action"], "pass")
            rules(self.conn, market_type=market, checked="2026-10-01")
            self.macro(bot, quotes=[quote(market_type=market)])
            self.assertEqual(self.records()[-1]["action"], "pass")

    def test_btc_windows_remain_separate_and_under_twenty_passes(self):
        for window in ("5m", "15m"):
            bot = students.BtcShortStudent(window)
            self.assertEqual(bot.market_type, f"btc_{window}")
            self.assertEqual(bot.student, f"btc_{window}_student")
            bot.evaluate_and_log(self.conn, event_id=window, bars=btc_bars(19), now=NOW)
            self.assertEqual(self.records()[-1]["action"], "pass")
            self.assertIsNone(self.records()[-1]["prob"])
            self.assertIn("at least 20 bars", self.records()[-1]["reasoning"])

    def test_btc_valid_baseline_fresh_rules_and_missing_gate(self):
        bot = students.BtcShortStudent("5m")
        args = dict(event_id="btc", bars=btc_bars(20), quotes=[quote(market_type="btc_5m", label="up")],
                    stake_cents=10, now=NOW)
        a = bot.evaluate_and_log(self.conn, **args)
        self.assertEqual(self.records()[-1]["action"], "pass")
        rules(self.conn, market_type="btc_5m")
        b = bot.evaluate_and_log(self.conn, **args)
        self.assertEqual(self.records()[-1]["action"], "bet")
        self.assertEqual(a["probabilities"], b["probabilities"])
        self.assertAlmostEqual(sum(b["probabilities"].values()), 1)
        self.assertIn("cross-platform-prediction-rules", b["note_ids"])

    def test_btc_zero_volatility_and_bad_cadence_fail_closed(self):
        bot = students.BtcShortStudent()
        bars = btc_bars()
        for bar in bars:
            bar.update(o=100, h=101, l=99, c=100)
        bot.evaluate_and_log(self.conn, event_id="flat", bars=bars, now=NOW)
        self.assertIn("volatility is zero", self.records()[-1]["reasoning"])
        bars = btc_bars()
        bars[-1]["ts"] = "2026-12-02T16:00:00Z"
        bot.evaluate_and_log(self.conn, event_id="gap", bars=bars, now=NOW)
        self.assertEqual(self.records()[-1]["action"], "pass")

    def test_btc_fifteen_minute_rules_cannot_inherit_five_minute_approval(self):
        bot = students.BtcShortStudent("15m")
        rules(self.conn, market_type="btc_5m")
        args = dict(event_id="btc15", bars=btc_bars(), now=NOW,
                    quotes=[quote(market_type="btc_15m", label="up")], stake_cents=10)
        bot.evaluate_and_log(self.conn, **args)
        self.assertEqual(self.records()[-1]["action"], "pass")
        rules(self.conn, market_type="btc_15m", checked="2026-10-01")
        bot.evaluate_and_log(self.conn, **args)
        self.assertEqual(self.records()[-1]["action"], "pass")
        rules(self.conn, market_type="btc_15m")
        bot.evaluate_and_log(self.conn, **args)
        self.assertEqual(self.records()[-1]["action"], "bet")
        self.assertEqual(self.records()[-1]["student"], "btc_15m_student")

    def test_invalid_student_modes_and_mismatched_quotes_rejected(self):
        for constructor, mode in ((students.MeteorologyStudent, "average"), (students.MacroStudent, "core"),
                                  (students.BtcShortStudent, "1m")):
            with self.assertRaises(ValueError):
                constructor(mode)
        with self.assertRaises(ValueError):
            self.weather(quotes=[quote(market_type="weather_low")])
        with self.assertRaises(ValueError):
            self.weather(quotes=[quote(label="invented")])

    def test_insufficient_passes_not_scored_after_resolution(self):
        self.macro(data_anomaly=True)
        predictions.resolve_event(self.conn, event_id="cpi-event", platform="unassigned",
                                  winning_outcome="unscored", now=NOW)
        self.assertEqual(predictions.calibration_stats(self.conn)["n_predictions"], 0)
        with self.assertRaises(ValueError):
            predictions.log_prediction(self.conn, event_id="bad", student="bad", platform="kalshi",
                                       market_type="cpi_yoy", outcome_label="x", prob=None,
                                       market_ask=.5, action="bet", now=NOW)

    def test_knowledge_load_record_use_and_owner_rejection(self):
        note = next(n for n in knowledge.load_notes(NOTE_DIR) if n["id"] == "cross-platform-prediction-rules")
        self.assertEqual(note["status"], "supported")
        self.assertIn("Chainlink TWAP", note["for_bots"])
        self.assertIn("weather_low_meteorologist", note["agents"])
        self.weather()
        uses = self.conn.execute("SELECT note_id, agent FROM note_uses WHERE note_id=?", (note["id"],)).fetchall()
        self.assertEqual(uses, [(note["id"], "weather_high_meteorologist")])
        knowledge.set_status(self.conn, note["id"], "rejected", set_by="tito", now=NOW)
        result = self.weather()
        self.assertNotIn(note["id"], result["note_ids"])

    def test_reporting_separates_students_and_reports_rule_statuses(self):
        self.weather()
        rules(self.conn, market_type="weather_low", checked="2026-10-01")
        text = "\n".join(pred_report.report_lines(self.conn, now=NOW))
        self.assertIn("weather_high_meteorologist", text)
        self.assertIn("kalshi / weather_high: missing", text)
        self.assertIn("kalshi / weather_low: stale", text)
        self.assertIn("Brier not available", text)
        self.assertIn("insufficient data", text)

    def test_no_account_order_or_schema_changes(self):
        before = self.conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall()
        rules(self.conn)
        self.weather()
        self.assertEqual(before, self.conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall())
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], 0)


class StructureTests(unittest.TestCase):
    def test_scanner_flags_overround_underround_and_longshots(self):
        result = students.scan_market_structure({
            "over": [quote(ask=.65, label="a"), quote(ask=.55, label="b")],
            "under": [quote(ask=.1, label="a"), quote(ask=.75, label="b")],
            "balanced": [quote(ask=.12, label="a"), quote(ask=.88, label="b")]})
        self.assertEqual([r["event_id"] for r in result["overround_flags"]], ["over", "under"])
        self.assertEqual([r["event_id"] for r in result["longshot_flags"]], ["under", "balanced"])

    def test_scanner_never_sums_cross_platform_duplicate_buckets(self):
        quotes = [quote(p, ask=.5, label=label) for p in ("kalshi", "polymarket") for label in ("a", "b")]
        self.assertEqual(students.scan_market_structure({"same-event": quotes})["overround_flags"], [])
        with self.assertRaises(ValueError):
            students.scan_market_structure({"x": [quote(), quote()]})
        with self.assertRaises(ValueError):
            students.scan_market_structure({"x": [quote(ask="nan")]})


class CommandTests(unittest.TestCase):
    def test_pred_report_runs_offline_on_empty_initialized_database(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "empty.db")
            sp.init_db(path).close()
            with open(path, "rb") as file:
                before = file.read()
            output = io.StringIO()
            with patch.object(service, "DB", path), patch("urllib.request.urlopen", side_effect=AssertionError("network")), \
                 contextlib.redirect_stdout(output):
                service.main(["service.py", "pred-report"])
            self.assertIn("No student predictions recorded", output.getvalue())
            self.assertIn("No network calls made", output.getvalue())
            with open(path, "rb") as file:
                self.assertEqual(before, file.read())

    def test_pred_report_does_not_create_or_initialize_database(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "missing.db")
            self.assertIn("No ledger database", "\n".join(pred_report.report(path)))
            self.assertFalse(os.path.exists(path))
            sqlite3.connect(path).close()
            self.assertIn("Empty database", "\n".join(pred_report.report(path)))
            with contextlib.closing(sqlite3.connect(path)) as conn:
                self.assertEqual(conn.execute("SELECT name FROM sqlite_master").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
