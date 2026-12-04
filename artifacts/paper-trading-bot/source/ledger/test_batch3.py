"""Offline Batch 3 tests: no provider requests, venue orders, or workspace secrets."""
import io
import json
import os
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import backtest
import bots
import circuit_breaker as cb
import data_health
import knowledge
import llm_agent as la
import market_data as md
import paper_broker as pb
import predictions as pred
import service
import setup_paper as sp

T = "2026-12-01T15:00:00Z"
NOW = datetime(2026, 12, 1, 15, tzinfo=timezone.utc)
ANSWER = '{"action":"take","size_factor":1,"reason":"offline test"}'


class DatabaseCase(unittest.TestCase):
    def setUp(self):
        self.conn = sp.init_db(":memory:")
        self.addCleanup(self.conn.close)


def fake_client(model, tier, error=None):
    client = Mock()
    client.provider = "gemini"
    client.model, client.tier = model, tier
    client.prices = dict(price_in_cents_per_mtok=300 if tier == "neon-paid" else 0,
                         price_out_cents_per_mtok=1500 if tier == "neon-paid" else 0)
    client.complete.return_value = ANSWER, 100, 20
    client.complete.side_effect = error
    return client


class GeminiTests(DatabaseCase):
    def clients(self, paid_error=None, hydrogen_error=None):
        paid = fake_client("gemini-4-neon", "neon-paid", paid_error)
        hydrogen = fake_client("gemini-4-hydrogen", "hydrogen-free", hydrogen_error)
        flash = fake_client("gemini-3.8-flash", "flash-free")
        lite = fake_client("gemini-3.5-flash-lite", "flash-lite-free")
        return paid, hydrogen, flash, lite

    def test_rest_request_and_usage_parsing(self):
        response = dict(candidates=[dict(content=dict(parts=[dict(text=ANSWER)]))],
                        usageMetadata=dict(promptTokenCount=123, candidatesTokenCount=45))
        opener = Mock(side_effect=lambda *a, **kw: io.BytesIO(json.dumps(response).encode()))
        client = la.GeminiClient(api_key="offline-test-key", opener=opener)
        self.assertEqual(client.complete("review this", 200), (ANSWER, 123, 45))
        req = opener.call_args.args[0]
        self.assertEqual(req.method, "POST")
        self.assertTrue(req.full_url.endswith("/gemini-4-hydrogen:generateContent"))
        self.assertNotIn("offline-test-key", req.full_url)
        self.assertEqual({k.lower(): v for k, v in req.header_items()}["x-goog-api-key"], "offline-test-key")
        body = json.loads(req.data)
        self.assertEqual(body["contents"][0]["parts"][0]["text"], "review this")
        self.assertEqual(body["generationConfig"]["maxOutputTokens"], 512)
        self.assertEqual(client.provider, "gemini")
        self.assertEqual(client.prices["price_in_cents_per_mtok"], 0)

    def test_paid_prices_and_missing_key_or_malformed_response_fail_closed(self):
        self.assertEqual(la.GeminiClient(model="gemini-4-neon").prices,
                         dict(price_in_cents_per_mtok=300, price_out_cents_per_mtok=1500))
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(RuntimeError):
            la.GeminiClient().complete("p", 20)
        for response in ({}, {"candidates": []}, dict(candidates=[dict(content=dict(parts=[dict(text="")]))])):
            opener = lambda *a, **kw: io.BytesIO(json.dumps(response).encode())
            with self.subTest(response=response), self.assertRaises(RuntimeError):
                la.GeminiClient(api_key="offline", opener=opener).complete("p", 20)

    def test_provider_exception_does_not_expose_key(self):
        opener = Mock(side_effect=RuntimeError("sensitive-offline-key"))
        with self.assertRaises(RuntimeError) as error:
            la.GeminiClient(api_key="sensitive-offline-key", opener=opener).complete("p", 20)
        self.assertNotIn("sensitive-offline-key", str(error.exception))

    def test_provider_registry_and_default_free_order(self):
        self.assertIs(la.PROVIDERS["anthropic"], la.AnthropicClient)
        self.assertIs(la.PROVIDERS["gemini"], la.GeminiClient)
        self.assertIs(la.PROVIDERS["gemini-tiered"], la.TieredGeminiClient)
        router = la.make_client("gemini-tiered", conn=self.conn)
        self.assertEqual([c.model for c in router.free_clients],
                         ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"])

    def test_routine_uses_hydrogen_without_paid_call(self):
        paid, hydrogen, flash, lite = self.clients()
        router = la.TieredGeminiClient(self.conn, paid_client=paid, free_clients=[hydrogen, flash, lite])
        self.assertEqual(router.complete("p", 20)[0], ANSWER)
        paid.complete.assert_not_called()
        flash.complete.assert_not_called()
        self.assertEqual((router.last_model, router.last_tier), (hydrogen.model, hydrogen.tier))
        self.assertEqual(router.prices, hydrogen.prices)

    def test_hydrogen_failure_uses_flash_then_lite(self):
        paid, hydrogen, flash, lite = self.clients(hydrogen_error=RuntimeError("quota"))
        router = la.TieredGeminiClient(self.conn, free_clients=[hydrogen, flash, lite])
        router.complete("p", 20)
        self.assertEqual(router.last_model, "gemini-3.8-flash")
        flash.complete.side_effect = RuntimeError("quota")
        router.complete("p", 20)
        self.assertEqual(router.last_model, "gemini-3.5-flash-lite")

    def test_complex_uses_neon_below_cap(self):
        paid, hydrogen, _, _ = self.clients()
        router = la.TieredGeminiClient(self.conn, paid_client=paid, free_clients=[hydrogen])
        router.complete("p", 20, complexity="complex")
        self.assertEqual(router.last_tier, "neon-paid")
        hydrogen.complete.assert_not_called()

    def add_cost(self, cents, tier="neon-paid", ts=None):
        ts = ts or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning, detail) "
                          "VALUES (?,'llm-review','note','model call',?)",
                          (ts, json.dumps(dict(cost_cents=cents, tier=tier))))
        self.conn.commit()

    def test_cap_reads_current_month_paid_spend_only(self):
        paid, hydrogen, _, _ = self.clients()
        router = la.TieredGeminiClient(self.conn, paid_client=paid, free_clients=[hydrogen])
        self.add_cost(10_000, ts="2020-01-01T00:00:00Z")
        self.add_cost(10_000, tier="hydrogen-free")
        self.assertEqual(router._paid_spend(), 0)
        router.complete("p", 20, complexity="complex")
        self.assertEqual(router.last_tier, "neon-paid")

    def test_over_cap_falls_back_and_notifies_once(self):
        paid, hydrogen, _, _ = self.clients()
        self.add_cost(901)
        notify = Mock()
        router = la.TieredGeminiClient(self.conn, paid_client=paid, free_clients=[hydrogen], notify=notify)
        for _ in range(2):
            router.complete("p", 20, complexity="complex")
        paid.complete.assert_not_called()
        self.assertEqual(router.last_tier, "hydrogen-free")
        notify.assert_called_once()
        self.assertEqual(self.conn.execute("SELECT severity, COUNT(*) FROM alerts WHERE dedupe_key=?",
                                           ("gemini-paid-fallback",)).fetchone(), ("attention", 1))

    def test_paid_network_error_falls_back_and_notifies_once(self):
        paid, hydrogen, _, _ = self.clients(paid_error=urllib.error.URLError("offline"))
        notify = Mock()
        router = la.TieredGeminiClient(self.conn, paid_client=paid, free_clients=[hydrogen], notify=notify)
        for _ in range(2):
            router.complete("p", 20, complexity="complex")
        self.assertEqual(router.last_model, hydrogen.model)
        notify.assert_called_once()

    def test_near_cap_reserves_worst_case_and_exact_cap_never_calls_paid(self):
        paid, hydrogen, _, _ = self.clients()
        for increment in (899.99, .01):
            with self.subTest(increment=increment):
                self.add_cost(increment)
                router = la.TieredGeminiClient(self.conn, paid_client=paid, free_clients=[hydrogen])
                router.complete("p", 200, complexity="complex")
                self.assertEqual(router.last_tier, "hydrogen-free")
        paid.complete.assert_not_called()

    def test_all_failing_raises_and_clears_previous_attribution(self):
        client = fake_client("gemini-4-hydrogen", "hydrogen-free")
        router = la.TieredGeminiClient(self.conn, free_clients=[client])
        router.complete("p", 20)
        client.complete.side_effect = RuntimeError("offline")
        with self.assertRaises(RuntimeError):
            router.complete("p", 20)
        self.assertIsNone(router.last_tier)

    def test_bot_logs_actual_selected_model_tier_and_cost(self):
        from test_llm_agent import ENTRY, Feed, Inner
        acct = sp.create_paper_account(self.conn, now=T)
        paid, hydrogen, _, _ = self.clients()
        router = la.TieredGeminiClient(self.conn, paid_client=paid, free_clients=[hydrogen])
        bot = la.LLMReviewBot(Inner(ENTRY), router)
        result = bot.propose(self.conn, acct, Feed())
        self.assertIn("hydrogen-free", result["proposed_by"])
        detail = json.loads(self.conn.execute(
            "SELECT detail FROM log_events WHERE actor='llm-review' AND reasoning='model call'").fetchone()[0])
        self.assertEqual((detail["model"], detail["tier"], detail["cost_cents"]),
                         ("gemini-4-hydrogen", "hydrogen-free", 0))
        # No last_tier means existing proposal attribution remains exactly unchanged.
        direct = fake_client("gemini-4-hydrogen", "hydrogen-free")
        del direct.last_tier
        del direct.last_model
        out = la.LLMReviewBot(Inner(ENTRY), direct).propose(self.conn, acct, Feed())
        self.assertEqual(out["proposed_by"], "llm-trend-mnq")

    def test_all_failures_skip_entry_but_never_review_exit(self):
        from test_llm_agent import ENTRY, EXIT, Feed, Inner
        acct = sp.create_paper_account(self.conn, now=T)
        router = la.TieredGeminiClient(self.conn, free_clients=[])
        self.assertIsNone(la.LLMReviewBot(Inner(ENTRY), router).propose(self.conn, acct, Feed()))
        self.assertEqual(la.LLMReviewBot(Inner(EXIT), router).propose(self.conn, acct, Feed()), EXIT)

    def test_service_wrap_passes_connection_to_router(self):
        with patch.dict(os.environ, LLM_REVIEW="1", LLM_PROVIDER="gemini-tiered"):
            wrapped = service._wrap(bots.TrendBot("test", "MNQ"), self.conn)
        self.assertIs(wrapped.client.conn, self.conn)

    def test_paid_model_spend_is_logged_at_actual_paid_prices(self):
        from test_llm_agent import ENTRY, Feed, Inner
        acct = sp.create_paper_account(self.conn, now=T)
        paid, hydrogen, _, _ = self.clients()
        router = la.TieredGeminiClient(self.conn, paid_client=paid, free_clients=[hydrogen])
        original = router.complete
        # A caller explicitly requests a complex review; routine review remains free by default.
        with patch.object(router, "complete", side_effect=lambda p, n: original(p, n, complexity="complex")):
            out = la.LLMReviewBot(Inner(ENTRY), router).propose(self.conn, acct, Feed())
        self.assertIn("neon-paid", out["proposed_by"])
        self.assertAlmostEqual(router._paid_spend(), (100 * 300 + 20 * 1500) / 1_000_000)


class PredictionTests(DatabaseCase):
    def rules(self, platform="Kalshi", checked="2026-12-01"):
        return pred.set_venue_rules(self.conn, platform=platform, market_type="binary",
                                    settlement_source="official source", cutoff_rule="before close",
                                    tie_rule="owner-checked tie rule", fee_formula="owner-checked fees",
                                    eligibility_note="owner checks eligibility; advisory only",
                                    rules_checked_on=checked, now=T)

    def prediction(self, **kwargs):
        values = dict(event_id="same-event", student="weather", platform="Kalshi", market_type="binary",
                      outcome_label="yes", prob=.8, market_ask=.5, stake_cents=1000, now=T)
        return pred.log_prediction(self.conn, **dict(values, **kwargs))

    def test_missing_and_stale_rules_refuse_bets(self):
        self.assertEqual(pred.rules_status(self.conn, "Kalshi", "binary", now=T), "missing")
        with self.assertRaisesRegex(ValueError, "venue rules missing or stale"):
            self.prediction()
        self.rules(checked="2026-10-31")
        self.assertEqual(pred.rules_status(self.conn, "Kalshi", "binary", now=T), "stale")
        with self.assertRaisesRegex(ValueError, "venue rules missing or stale"):
            self.prediction()
        self.rules()
        self.prediction()
        self.assertEqual(pred.rules_status(self.conn, "Kalshi", "binary", now=T), "ok")
        self.assertEqual(self.conn.execute("SELECT kind FROM log_events WHERE actor='predictions'").fetchone()[0],
                         "signal")

    def test_rules_boundaries_future_dates_and_latest_append(self):
        self.rules(checked="2026-11-01")
        self.assertEqual(pred.rules_status(self.conn, "Kalshi", "binary", now=T), "ok")
        self.rules(checked="2026-12-02")
        self.assertEqual(pred.rules_status(self.conn, "Kalshi", "binary", now=T), "stale")
        self.assertEqual(pred.get_venue_rules(self.conn, "Kalshi", "binary")["rules_checked_on"], "2026-12-02")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM log_events WHERE actor='venue_rules'").fetchone()[0], 2)
        for checked in ("2026-2-1", "2026-02-30", ""):
            with self.subTest(checked=checked), self.assertRaises(ValueError):
                self.rules(checked=checked)

    def test_cross_platform_cap(self):
        self.rules()
        self.rules("Polymarket")
        self.prediction(stake_cents=600, max_event_stake_cents=1000)
        with self.assertRaisesRegex(ValueError, "cross-platform cap"):
            self.prediction(platform="Polymarket", stake_cents=401, max_event_stake_cents=1000)
        self.prediction(platform="Polymarket", stake_cents=400, max_event_stake_cents=1000)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM log_events WHERE actor='predictions'").fetchone()[0], 2)

    def test_settlement_is_platform_specific_and_independent_sample_is_shared(self):
        for platform in ("Kalshi", "Polymarket"):
            self.rules(platform)
            self.prediction(platform=platform, fee_est=.5)
        pred.resolve_event(self.conn, event_id="same-event", platform="Kalshi", winning_outcome="yes", now=T)
        partial = pred.calibration_stats(self.conn)
        self.assertEqual(partial["n_predictions"], 1)
        pred.resolve_event(self.conn, event_id="same-event", platform="Polymarket", winning_outcome="no", now=T)
        stats = pred.calibration_stats(self.conn)
        self.assertEqual((stats["n_predictions"], stats["n_independent_events"]), (2, 1))
        self.assertAlmostEqual(stats["brier_score"], (.04 + .64) / 2)
        self.assertEqual(stats["per_platform"]["Kalshi"]["paper_pnl_cents"], 950)
        self.assertEqual(stats["per_platform"]["Polymarket"]["paper_pnl_cents"], -1050)
        self.assertEqual(stats["verdict"], "insufficient data")

    def test_passes_can_be_logged_without_rules_but_cannot_commit_cash(self):
        self.prediction(action="pass", stake_cents=0, market_ask=0)
        with self.assertRaises(ValueError):
            self.prediction(action="pass", stake_cents=1)
        pred.resolve_event(self.conn, event_id="same-event", platform="Kalshi", winning_outcome="yes", now=T)
        stats = pred.calibration_stats(self.conn)
        self.assertEqual(stats["per_platform"]["Kalshi"]["paper_pnl_cents"], 0)
        self.assertAlmostEqual(stats["brier_score"], .04)

    def test_student_filter_and_thirty_independent_events_do_not_claim_proven(self):
        self.rules()
        for i in range(30):
            self.prediction(event_id=f"event-{i}", student="student-a")
            pred.resolve_event(self.conn, event_id=f"event-{i}", platform="Kalshi", winning_outcome="yes", now=T)
        self.assertEqual(pred.calibration_stats(self.conn, "student-b")["n_independent_events"], 0)
        stats = pred.calibration_stats(self.conn, "student-a")
        self.assertEqual(stats["n_independent_events"], 30)
        self.assertIn("not proof", stats["verdict"])

    def test_invalid_numbers_cannot_bypass_rules_or_cap(self):
        self.rules()
        for kwargs in (dict(prob=float("nan")), dict(prob=1.01), dict(market_ask=-.1),
                       dict(market_ask=0), dict(stake_cents=-1), dict(stake_cents=1.5),
                       dict(fee_est=float("inf")), dict(action="live"), dict(event_id="")):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.prediction(**kwargs)

    def test_cannot_backfill_prediction_after_platform_resolution(self):
        self.rules()
        pred.resolve_event(self.conn, event_id="same-event", platform="Kalshi", winning_outcome="yes", now=T)
        with self.assertRaisesRegex(ValueError, "already resolved"):
            self.prediction()


def series(closes):
    return [dict(ts=(NOW + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 o=c, h=c + .5, l=c - .5, c=c) for i, c in enumerate(closes)]


class DataHealthTests(DatabaseCase):
    def test_valid_bars_and_optional_gap_default(self):
        bars = series([100, 101, 102])
        self.assertTrue(data_health.check_bars(bars)["ok"])
        bars[-1]["ts"] = "2026-12-02T15:00:00Z"
        self.assertTrue(data_health.check_bars(bars)["ok"])
        self.assertFalse(data_health.check_bars(bars, max_gap_minutes=5)["ok"])

    def test_bad_ohlc_positive_prices_and_price_spikes(self):
        for changes in (dict(l=102), dict(h=99), dict(c=0), dict(o=float("nan")), dict(c=1000, h=1001)):
            bars = series([100, 101])
            bars[-1].update(changes)
            with self.subTest(changes=changes):
                self.assertFalse(data_health.check_bars(bars)["ok"])
        for invalid in ([], None, [None], [{}]):
            self.assertFalse(data_health.check_bars(invalid)["ok"])

    def test_jump_limit_includes_boundary_and_fresh_bars_pass(self):
        self.assertTrue(data_health.check_bars(series([100, 85]))["ok"])
        self.assertTrue(data_health.check_bars(series([100, 115]))["ok"])
        self.assertTrue(data_health.check_bars(series([100, 101]), now=NOW + timedelta(minutes=1),
                                               stale_after_seconds=60)["ok"])

    def test_duplicate_reversed_naive_and_non_utc_timestamps(self):
        for ts in ("2026-12-01T15:00:00Z", "2026-12-01T14:00:00Z", "garbage",
                   "2026-12-01T15:01:00", "2026-12-01T15:01:00-08:00"):
            bars = series([100, 101])
            bars[-1]["ts"] = ts
            with self.subTest(ts=ts):
                self.assertFalse(data_health.check_bars(bars)["ok"])

    def test_stale_data_logs_error_and_dedupes_urgent_notifications(self):
        notify = Mock()
        for _ in range(2):
            result = data_health.guard_and_alert(self.conn, "MNQ", series([100, 101]), notify=notify,
                                                 now=NOW + timedelta(minutes=10), stale_after_seconds=60)
            self.assertFalse(result["ok"])
            self.assertIn("latest bar is stale", result["issues"])
        notify.assert_called_once()
        self.assertEqual(self.conn.execute("SELECT severity FROM alerts").fetchall(), [("urgent",)])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM log_events WHERE actor='data-health' AND kind='error'").fetchone()[0], 2)


class PullbackTests(DatabaseCase):
    def setUp(self):
        super().setUp()
        self.acct = sp.create_paper_account(self.conn, now="2026-11-01T00:00:00Z")

    def feed(self, prices=None):
        feed = md.ReplayFeed({"MNQ": series(prices or [100 + i for i in range(80)] + [170])})
        feed.pos = feed.length - 1
        return feed

    def test_enters_long_with_one_atr_stop_and_respects_risk_cap(self):
        feed = self.feed()
        bot = bots.PullbackBot("pullback", "MNQ")
        p = bot.propose(self.conn, self.acct, feed)
        self.assertIsNotNone(p)
        self.assertEqual(p["side"], "buy")
        self.assertAlmostEqual(p["entry_price"] - p["stop_price"], bots._atr(feed.history("MNQ"), 14), places=2)
        self.assertLessEqual(p["quantity"], 5)
        self.assertLessEqual(p["risk_cents"], 5_000_000 * .005)
        result = cb.evaluate(self.conn, p, now=feed.now_ts())
        self.assertEqual(result["decision"], "approved", result["reasons"])

    def test_exits_long_on_mean_reversion_even_with_zero_atr(self):
        feed = self.feed()
        bot = bots.PullbackBot("pullback", "MNQ")
        p = bot.propose(self.conn, self.acct, feed)
        result = cb.evaluate(self.conn, p, now=feed.now_ts())
        pb.execute(self.conn, result["order_id"], p["entry_price"], feed.now_ts())
        with patch.object(bots, "_atr", return_value=0):
            exit_order = bot.propose(self.conn, self.acct, self.feed([100 + i for i in range(82)]))
        self.assertEqual((exit_order["side"], exit_order["quantity"], exit_order["risk_cents"], exit_order["stop_price"]),
                         ("sell", p["quantity"], 0, None))

    def test_short_mirror_and_long_only(self):
        feed = self.feed([200 - i for i in range(80)] + [130])
        self.assertEqual(bots.PullbackBot("short", "MNQ").propose(self.conn, self.acct, feed)["side"], "sell")
        self.assertIsNone(bots.PullbackBot("long", "MNQ", long_only=True).propose(self.conn, self.acct, feed))

    def test_short_exit_and_flat_warmup(self):
        bot = bots.PullbackBot("short", "MNQ")
        feed = self.feed([200 - i for i in range(80)] + [130])
        p = bot.propose(self.conn, self.acct, feed)
        result = cb.evaluate(self.conn, p, now=feed.now_ts())
        self.assertEqual(result["decision"], "approved", result["reasons"])
        pb.execute(self.conn, result["order_id"], p["entry_price"], feed.now_ts())
        exit_order = bot.propose(self.conn, self.acct, self.feed([200 - i for i in range(82)]))
        self.assertEqual((exit_order["side"], exit_order["stop_price"]), ("buy", None))
        self.assertIsNone(bot.propose(self.conn, self.acct, self.feed([100, 101])))

    def test_zero_atr_and_insufficient_size_log_no_trade(self):
        for atr in (0, 100_000):
            bot = bots.PullbackBot("safe", "MNQ")
            # Large ATR otherwise prevents any entry signal; isolate sizing with zero entry threshold.
            if atr:
                bot.entry_atr_mult = .000001
            with patch.object(bots, "_atr", return_value=atr):
                self.assertIsNone(bot.propose(self.conn, self.acct, self.feed()))
        reasons = [r[0] for r in self.conn.execute("SELECT reasoning FROM log_events WHERE kind='no_trade'")]
        self.assertTrue(any("ATR is 0" in r for r in reasons))
        self.assertTrue(any("one contract risks more" in r for r in reasons))

    def test_notes_are_logged_for_pullback(self):
        notes = os.path.join(os.path.dirname(__file__), "research_notes")
        p = bots.PullbackBot("notes", "MNQ").propose(self.conn, self.acct, self.feed(), notes)
        self.assertIn("core-survival-rules", p["reasoning"])
        self.assertGreater(self.conn.execute("SELECT COUNT(*) FROM note_uses").fetchone()[0], 0)

    def test_runs_through_all_cost_stress_profiles(self):
        prices = [100 + i for i in range(80)]
        for i in range(4):
            start = prices[-1]
            prices.extend([start - 8, start + 2, start + 3, start + 4])
        result = backtest.cost_stress({"MNQ": series(prices)}, {}, make_bot=backtest.make_pullback_bot)
        for profile in backtest.PROFILES:
            self.assertGreater(result[profile]["n_trades"], 0)
        self.assertIsInstance(result["survives_pessimistic"], bool)

    def test_cli_defaults_to_trend_and_accepts_pullback(self):
        bars = {"MNQ": series([100, 101])}
        fake_result = {p: dict(total_cents=0, n_trades=0) for p in backtest.PROFILES}
        fake_result["survives_pessimistic"] = False
        for suffix in ([], ["trend"], ["pullback"]):
            with self.subTest(suffix=suffix), patch.object(md, "load_firstrate", return_value=(bars, 0)), \
                    patch.object(backtest, "cost_stress", return_value=fake_result) as stress, \
                    patch("builtins.print"):
                service.main(["service.py", "cost-stress", "offline.csv", "MNQ"] + suffix)
                if suffix == ["pullback"]:
                    self.assertIs(stress.call_args.kwargs["make_bot"], backtest.make_pullback_bot)
                else:
                    self.assertEqual(stress.call_args.args[1]["channel"], 20)
        with self.assertRaises(SystemExit):
            service.main(["service.py", "cost-stress", "offline.csv", "MNQ", "unknown"])


if __name__ == "__main__":
    unittest.main()
