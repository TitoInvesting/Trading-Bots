"""Offline Batch 8 tests. Fake credentials, mocked HTTP, ephemeral paper ledgers."""
import contextlib
import io
import json
import math
import os
import unittest
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import Mock, patch

import bots
import circuit_breaker as cb
import instruments
import ledger_chain as lc
import live_feeds as feeds
import llm_agent
import market_data
import paper_broker as pb
import service
import setup_paper as sp

NOW = "2026-12-01T15:00:00Z"  # Tuesday, 10am ET
ANSWER = '{"action":"take","size_factor":1,"reason":"offline"}'


def response(data):
    return io.BytesIO(json.dumps(data).encode())


def bar(ts=NOW, close=100):
    return dict(ts=ts, o=close, h=close + 1, l=close - 1, c=close)


def feed_for(inst, prices, *, now=NOW, width=10):
    end = datetime.fromisoformat(now.replace("Z", "+00:00"))
    bars = [dict(ts=(end - timedelta(minutes=len(prices) - i - 1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 o=p, h=p + width, l=p - width, c=p) for i, p in enumerate(prices)]
    feed = market_data.ReplayFeed({inst: bars})
    feed.pos = feed.length - 1
    return feed


class GeminiTests(unittest.TestCase):
    def client(self, parts):
        opener = Mock(side_effect=lambda *a, **kw: response(dict(
            candidates=[dict(content=dict(parts=parts))],
            usageMetadata=dict(promptTokenCount=10, candidatesTokenCount=20))))
        return llm_agent.GeminiClient(api_key="offline-gemini-test", opener=opener), opener

    def test_timeout_defaults_to_sixty_seconds_and_is_forwarded(self):
        client, opener = self.client([dict(text=ANSWER)])
        self.assertEqual(client.timeout, 60)
        client.complete("test", 300)
        self.assertEqual(opener.call_args.kwargs["timeout"], 60)

    def test_custom_timeout_is_forwarded(self):
        _, opener = self.client([dict(text=ANSWER)])
        client = llm_agent.GeminiClient(api_key="offline-gemini-test", opener=opener, timeout=90)
        client.complete("test", 300)
        self.assertEqual(opener.call_args.kwargs["timeout"], 90)

    def test_output_budget_minimum_and_larger_requests(self):
        for requested, expected in ((1, 512), (300, 512), (512, 512), (1024, 1024)):
            client, opener = self.client([dict(text=ANSWER)])
            self.assertEqual(client.complete("test", requested), (ANSWER, 10, 20))
            self.assertEqual(json.loads(opener.call_args.args[0].data)["generationConfig"]["maxOutputTokens"], expected)

    def test_joins_final_text_without_thinking(self):
        client, _ = self.client([dict(text="private reasoning", thought=True),
                                  dict(text=ANSWER[:20]), dict(text=7), dict(text=ANSWER[20:])])
        text, _, _ = client.complete("test", 300)
        self.assertEqual(text, ANSWER)
        self.assertEqual(llm_agent.parse_review(text)[0], "take")
        self.assertNotIn("private reasoning", text)

    def test_fallback_to_text_if_only_thought_parts(self):
        client, _ = self.client([dict(text=ANSWER, thought=True)])
        self.assertEqual(client.complete("test", 300)[0], ANSWER)

    def test_http_error_status_and_scrubbed_snippet(self):
        key = "offline-sensitive-key"
        body = f'quota rejected key={key} token=private-value AIza' + "A" * 30
        error = urllib.error.HTTPError("https://example.invalid?key=" + key, 429, "rejected", {},
                                       io.BytesIO(body.encode()))
        client = llm_agent.GeminiClient(api_key=key, opener=Mock(side_effect=error))
        with self.assertRaises(RuntimeError) as caught:
            client.complete("test", 100)
        text = str(caught.exception)
        self.assertIn("429", text)
        self.assertIn("quota", text)
        self.assertNotIn(key, text)
        self.assertNotIn("private-value", text)
        self.assertNotIn("AIza" + "A" * 30, text)

    def test_reported_thinking_tokens_are_included_in_spending(self):
        opener = Mock(side_effect=lambda *a, **kw: response(dict(
            candidates=[dict(content=dict(parts=[dict(text=ANSWER)]))],
            usageMetadata=dict(promptTokenCount=10, candidatesTokenCount=20, thoughtsTokenCount=30))))
        client = llm_agent.GeminiClient(api_key="offline", opener=opener)
        self.assertEqual(client.complete("test", 300)[1:], (10, 50))


class FeedTests(unittest.TestCase):
    def alpaca_opener(self):
        def open_request(req, **kw):
            symbol = urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)["symbols"][0]
            return response(dict(bars={symbol: [
                dict(t="2026-12-01T14:00:00.123456Z", o=100, h=102, l=99, c=101),
                dict(t="2026-12-01T13:00:00+00:00", o=100, h=102, l=99, c=100)]}))
        return Mock(side_effect=open_request)

    def test_alpaca_one_get_per_symbol_headers_and_normalization(self):
        opener = self.alpaca_opener()
        bars = feeds.fetch_alpaca_crypto_bars(["BTC/USD", "ETH/USD"], api_key="offline-public",
                                             secret_key="offline-secret", opener=opener)
        self.assertEqual(opener.call_count, 2)
        self.assertEqual(set(bars), {"BTC/USD", "ETH/USD"})
        for call in opener.call_args_list:
            req = call.args[0]
            self.assertEqual(req.method, "GET")
            self.assertEqual(urllib.parse.urlsplit(req.full_url).hostname, "data.alpaca.markets")
            self.assertEqual(urllib.parse.urlsplit(req.full_url).path, "/v1beta3/crypto/us/bars")
            self.assertNotIn("offline-", req.full_url)
            self.assertEqual(len(urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)["symbols"]), 1)
        self.assertEqual(bars["BTC/USD"][0]["ts"], "2026-12-01T13:00:00Z")
        self.assertEqual(bars["BTC/USD"][-1]["ts"], "2026-12-01T14:00:00Z")

    def test_alpaca_recent_lookback_descending_query_and_oldest_first_output(self):
        now = datetime(2026, 12, 3, 0, 1, tzinfo=timezone.utc)
        clock = Mock(wraps=datetime)
        clock.now.return_value = now
        for timeframe, limit, days in (("1Hour", 100, 14), ("1Day", 5, 30), ("1Day", 100, 200)):
            with self.subTest(timeframe=timeframe, limit=limit), patch.object(feeds, "datetime", clock):
                opener = self.alpaca_opener()
                result = feeds.fetch_alpaca_crypto_bars(["BTC/USD"], timeframe=timeframe, limit=limit,
                                                       api_key="offline", secret_key="offline", opener=opener)
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(opener.call_args.args[0].full_url).query)
                self.assertEqual(query["sort"], ["desc"])
                self.assertEqual(query["start"], [(now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")])
                timestamps = [b["ts"] for b in result["BTC/USD"]]
                self.assertEqual(len(timestamps), 2)
                self.assertEqual(timestamps, sorted(timestamps))

    def test_crypto_whitelist_rejects_unlisted_before_network(self):
        for names in (["PEPE/USD"], ["BTC/USD", "SHIB/USD"], ["BTC/EUR"], ["BTC/USD/../../orders"]):
            opener = Mock()
            with self.subTest(names=names), self.assertRaises(ValueError):
                feeds.fetch_alpaca_crypto_bars(names, api_key="offline", secret_key="offline", opener=opener)
            opener.assert_not_called()

    def test_alpaca_reads_named_environment_credentials(self):
        with patch.dict(os.environ, dict(ALPACA_CRYPTO_API_KEY="offline-public", ALPACA_CRYPTO_SECRET_KEY="offline-secret")):
            opener = self.alpaca_opener()
            feeds.fetch_alpaca_crypto_bars(["SOL/USD"], opener=opener)
            headers = {k.lower(): v for k, v in opener.call_args.args[0].header_items()}
            self.assertEqual(headers["apca-api-key-id"], "offline-public")
            self.assertEqual(headers["apca-api-secret-key"], "offline-secret")

    def test_alpaca_rejects_invalid_ohlc(self):
        opener = Mock(side_effect=lambda *a, **kw: response(dict(bars={"BTC/USD": [
            dict(t=NOW, o=100, h=90, l=99, c=100)]})))
        with self.assertRaisesRegex(ValueError, "health"):
            feeds.fetch_alpaca_crypto_bars(["BTC/USD"], api_key="offline", secret_key="offline", opener=opener)

    def test_alpaca_omits_still_forming_candles(self):
        clock = Mock(wraps=datetime)
        clock.now.return_value = datetime(2026, 12, 1, 14, 30, tzinfo=timezone.utc)
        with patch.object(feeds, "datetime", clock):
            result = feeds.fetch_alpaca_crypto_bars(["BTC/USD"], api_key="offline", secret_key="offline",
                                                   opener=self.alpaca_opener())
        self.assertEqual(len(result["BTC/USD"]), 1)
        self.assertEqual(result["BTC/USD"][0]["ts"], "2026-12-01T13:00:00Z")

    def oanda_opener(self):
        def candle(ts, complete):
            return dict(time=ts, complete=complete, mid=dict(o="1.10", h="1.12", l="1.09", c="1.11"))
        return Mock(side_effect=lambda *a, **kw: response(dict(candles=[
            candle("2026-12-01T14:00:00.123456789Z", True),
            candle("2026-12-01T15:00:00.000000000Z", False),
            candle("2026-12-01T13:00:00.000000000Z", True)])))

    def test_oanda_practice_only_complete_candles_and_mid_prices(self):
        opener = self.oanda_opener()
        result = feeds.fetch_oanda_forex_bars(["EUR_USD"], api_key="offline-oanda", opener=opener)
        req = opener.call_args.args[0]
        url = urllib.parse.urlsplit(req.full_url)
        self.assertEqual((req.method, url.hostname, url.path),
                         ("GET", "api-fxpractice.oanda.com", "/v3/instruments/EUR_USD/candles"))
        self.assertEqual(urllib.parse.parse_qs(url.query)["price"], ["M"])
        self.assertNotIn("api-fxtrade", req.full_url)
        self.assertEqual(len(result["EUR_USD"]), 2)
        self.assertEqual(result["EUR_USD"][-1], dict(ts="2026-12-01T14:00:00Z", o=1.1, h=1.12, l=1.09, c=1.11))

    def test_oanda_environment_key_and_multiple_pairs(self):
        opener = self.oanda_opener()
        with patch.dict(os.environ, {"OANDA_FOREX_PAPER_API_KEY": "offline-oanda"}):
            result = feeds.fetch_oanda_forex_bars(["EUR_USD", "USD_JPY"], opener=opener)
        self.assertEqual(len(result), 2)
        self.assertEqual(opener.call_count, 2)

    def test_oanda_unknown_pair_and_malformed_candles_fail_closed(self):
        opener = Mock()
        with self.assertRaises(ValueError):
            feeds.fetch_oanda_forex_bars(["EUR_USD/../orders"], api_key="offline", opener=opener)
        opener.assert_not_called()
        opener.side_effect = lambda *a, **kw: response(dict(candles=[
            dict(time=NOW, complete=True, mid=dict(o="nan", h="1.2", l="1.1", c="1.15"))]))
        with self.assertRaises(ValueError):
            feeds.fetch_oanda_forex_bars(["EUR_USD"], api_key="offline", opener=opener)

    def test_provider_errors_never_expose_credentials(self):
        for fn, args, kwargs in ((feeds.fetch_alpaca_crypto_bars, (["BTC/USD"],), dict(secret_key="offline-secret")),
                                  (feeds.fetch_oanda_forex_bars, (["EUR_USD"],), {})):
            opener = Mock(side_effect=RuntimeError("offline-sensitive-key offline-secret"))
            with self.assertRaises(RuntimeError) as caught:
                fn(*args, api_key="offline-sensitive-key", opener=opener, **kwargs)
            self.assertNotIn("offline-sensitive", str(caught.exception))
            self.assertNotIn("offline-secret", str(caught.exception))

    def test_bad_request_parameters_fail_before_network(self):
        opener = Mock()
        for kwargs in (dict(limit=0), dict(limit=True), dict(timeframe="1Hour&orders=1")):
            with self.assertRaises(ValueError):
                feeds.fetch_alpaca_crypto_bars(["BTC/USD"], api_key="offline", secret_key="offline",
                                               opener=opener, **kwargs)
        for kwargs in (dict(count=-1), dict(granularity="../orders")):
            with self.assertRaises(ValueError):
                feeds.fetch_oanda_forex_bars(["EUR_USD"], api_key="offline", opener=opener, **kwargs)
        opener.assert_not_called()

    def test_redirect_handler_refuses_forwarding_credentials(self):
        with self.assertRaises(RuntimeError):
            feeds._NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.invalid")


class DatabaseCase(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"LEDGER_BACKEND": "sqlite"})
        env.start()
        self.addCleanup(env.stop)
        self.conn = sp.init_db(":memory:")
        self.addCleanup(self.conn.close)


class PollingTests(DatabaseCase):
    def test_advance_only_new_bars_and_defensive_history(self):
        batch = {"BTC/USD": [bar()]}
        fetch = Mock(side_effect=lambda: batch)
        feed = feeds.LivePollingFeed(["BTC/USD"], fetch)
        self.assertIsNone(feed.last("BTC/USD"))
        self.assertIsNone(feed.now_ts())
        self.assertTrue(feed.advance())
        self.assertFalse(feed.advance())
        batch["BTC/USD"] = [bar(), bar("2026-12-01T16:00:00Z", 101)]
        self.assertTrue(feed.advance())
        self.assertEqual(feed.now_ts(), "2026-12-01T16:00:00Z")
        self.assertEqual(feed.instruments(), ["BTC/USD"])
        feed.history("BTC/USD")[-1]["c"] = 0
        self.assertEqual(feed.last("BTC/USD")["c"], 101)

    def test_corrupt_or_missing_instrument_does_not_partially_advance(self):
        batch = {"BTC/USD": [bar()], "ETH/USD": [bar()]}
        feed = feeds.LivePollingFeed(["BTC/USD", "ETH/USD"], lambda: batch, conn=self.conn)
        self.assertTrue(feed.advance())
        batch["BTC/USD"] = [bar("2026-12-01T16:00:00Z")]
        batch["ETH/USD"] = [dict(bar(), l=110)]
        self.assertFalse(feed.advance())
        self.assertEqual(feed.now_ts(), NOW)
        self.assertGreater(self.conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 0)
        del batch["ETH/USD"]
        self.assertFalse(feed.advance())

    def test_poll_failure_keeps_previous_data(self):
        fetch = Mock(side_effect=[{"EUR_USD": [bar()]}, OSError("secret must not be logged")])
        feed = feeds.LivePollingFeed(["EUR_USD"], fetch, conn=self.conn)
        self.assertTrue(feed.advance())
        self.assertFalse(feed.advance())
        self.assertEqual(feed.now_ts(), NOW)
        rows = self.conn.execute("SELECT reasoning,detail FROM log_events").fetchall()
        self.assertNotIn("secret must not be logged", str(rows))

    def test_older_bar_cannot_rewind_feed(self):
        fetch = Mock(side_effect=[{"BTC/USD": [bar()]}, {"BTC/USD": [bar("2026-12-01T14:00:00Z")]}])
        feed = feeds.LivePollingFeed(["BTC/USD"], fetch)
        self.assertTrue(feed.advance())
        self.assertFalse(feed.advance())
        self.assertEqual(feed.now_ts(), NOW)

    def test_explicitly_open_bar_is_refused_and_alerted(self):
        feed = feeds.LivePollingFeed(["BTC/USD"], lambda: {"BTC/USD": [dict(bar(), complete=False)]},
                                      conn=self.conn)
        self.assertFalse(feed.advance())
        self.assertIsNone(feed.now_ts())
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 1)


class PaperTradingTests(DatabaseCase):
    def crypto_feed(self, bot_type, now=NOW, exit=False):
        prices = [60000 + i * 10 for i in range(80)] + ([60700] if bot_type is bots.PullbackBot else [61000])
        if exit:
            prices.append(61200 if bot_type is bots.PullbackBot else 59000)
        return feed_for("BTC/USD", prices, now=now)

    def fill_proposal(self, proposal, now):
        self.assertIsNotNone(proposal)
        decision = cb.evaluate(self.conn, proposal, now=now)
        self.assertEqual(decision["decision"], "approved", decision["reasons"])
        return pb.execute(self.conn, decision["order_id"],
                          pb.fill_price(proposal["side"], proposal["entry_price"], proposal["instrument"]), now)

    def test_crypto_defaults_and_hash_chain(self):
        aid = sp.create_crypto_paper_account(self.conn, now=NOW)
        row = self.conn.execute("SELECT market,mode,platform FROM accounts WHERE id=?", (aid,)).fetchone()
        self.assertEqual(row, ("crypto", "paper", "alpaca-paper"))
        self.assertEqual(self.conn.execute("SELECT SUM(amount_cents) FROM entries WHERE account_id=?", (aid,)).fetchone()[0], 100000)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM instrument_limits WHERE account_id=?", (aid,)).fetchone()[0], 4)
        self.assertTrue(lc.verify_chain(self.conn)[0])

    def test_crypto_fractional_entry_exit_both_bots_through_breaker_and_broker(self):
        for index, bot_type in enumerate((bots.PullbackBot, bots.TrendBot)):
            aid = sp.create_crypto_paper_account(self.conn, name=f"crypto-test-{index}", now=NOW)
            bot = bot_type(f"bot-{index}", "BTC/USD")
            feed = self.crypto_feed(bot_type)
            p = bot.propose(self.conn, aid, feed)
            self.assertIsNotNone(p)
            self.assertGreater(p["quantity"], 0)
            self.assertLess(p["quantity"], 1)
            self.assertEqual(Decimal(str(p["quantity"])) % Decimal("0.0001"), 0)
            self.assertLessEqual(p["risk_cents"], 1000)
            self.assertEqual(p["margin_per_unit_cents"], round(p["entry_price"] * 100))
            fill = self.fill_proposal(p, feed.now_ts())
            self.assertGreater(fill["fee_cents"], 0)
            self.assertEqual(fill["fee_cents"], round(fill["price"] * p["quantity"] * 25 / 100))
            self.assertLessEqual(p["quantity"] * p["margin_per_unit_cents"] + fill["fee_cents"], 100000)
            exit_feed = self.crypto_feed(bot_type, exit=True)
            exit_p = bot.propose(self.conn, aid, exit_feed)
            self.assertEqual(exit_p["risk_cents"], 0)
            self.fill_proposal(exit_p, exit_feed.now_ts())
            self.assertAlmostEqual(pb.position_state(self.conn, aid, "BTC/USD")[0], 0)
        self.assertTrue(lc.verify_chain(self.conn)[0])

    def test_crypto_night_and_weekend_entry_blackouts_both_bots(self):
        aid = sp.create_crypto_paper_account(self.conn, now=NOW)
        for bot_type in (bots.TrendBot, bots.PullbackBot):
            bot = bot_type("guarded", "BTC/USD")
            for now in ("2026-12-02T01:00:00Z", "2026-12-01T08:59:00Z", "2026-12-05T15:00:00Z"):
                with self.subTest(bot=bot_type, now=now):
                    self.assertIsNone(bot.propose(self.conn, aid, self.crypto_feed(bot_type, now)))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM log_events WHERE kind='no_trade'").fetchone()[0], 6)

    def test_crypto_exit_is_not_blocked_by_weekend(self):
        aid = sp.create_crypto_paper_account(self.conn, now=NOW)
        bot = bots.PullbackBot("safe-exit", "BTC/USD")
        self.fill_proposal(bot.propose(self.conn, aid, self.crypto_feed(bots.PullbackBot)), NOW)
        exit_feed = self.crypto_feed(bots.PullbackBot, now="2026-12-05T15:00:00Z", exit=True)
        self.fill_proposal(bot.propose(self.conn, aid, exit_feed), exit_feed.now_ts())
        self.assertEqual(pb.position_state(self.conn, aid, "BTC/USD")[0], 0)

    def test_below_minimum_size_logs_skip(self):
        aid = sp.create_crypto_paper_account(self.conn, size_cents=1, now=NOW)
        self.assertIsNone(bots.TrendBot("too-small", "BTC/USD").propose(
            self.conn, aid, self.crypto_feed(bots.TrendBot)))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM log_events WHERE kind='no_trade'").fetchone()[0], 1)

    def test_gemini_review_keeps_fractional_step_instead_of_rounding_btc_to_zero(self):
        aid = sp.create_crypto_paper_account(self.conn, now=NOW)
        inner = bots.PullbackBot("reviewed", "BTC/USD")
        feed = self.crypto_feed(bots.PullbackBot)
        original = inner.propose(self.conn, aid, feed)
        client = Mock(spec=["prices", "complete", "provider", "model", "tier", "min_output_tokens"])
        client.provider, client.model, client.tier = "gemini", "offline-model", "offline-tier"
        client.min_output_tokens = 512
        client.prices = dict(price_in_cents_per_mtok=0, price_out_cents_per_mtok=0)
        client.complete.return_value = ('{"action":"take","size_factor":0.5,"reason":"offline"}', 10, 20)
        proposal = llm_agent.LLMReviewBot(inner, client).propose(self.conn, aid, feed)
        self.assertIsNotNone(proposal)
        self.assertLessEqual(proposal["quantity"], original["quantity"] / 2)
        self.assertEqual(Decimal(str(proposal["quantity"])) % Decimal("0.0001"), 0)
        self.assertLessEqual(proposal["risk_cents"], original["risk_cents"])
        self.fill_proposal(proposal, NOW)

    def test_gemini_minimum_budget_cannot_bypass_existing_cost_caps(self):
        aid = sp.create_crypto_paper_account(self.conn, now=NOW)
        opener = Mock()
        client = llm_agent.GeminiClient(api_key="offline", opener=opener,
                                        prices=dict(price_in_cents_per_mtok=0, price_out_cents_per_mtok=1000))
        bot = llm_agent.LLMReviewBot(bots.PullbackBot("capped", "BTC/USD"), client, per_decision_cents=.4)
        self.assertIsNone(bot.propose(self.conn, aid, self.crypto_feed(bots.PullbackBot)))
        opener.assert_not_called()

    def test_crypto_cash_sizing_accounts_for_other_committed_positions(self):
        aid = sp.create_crypto_paper_account(self.conn, now=NOW)
        bot = bots.TrendBot("btc", "BTC/USD")
        feed = self.crypto_feed(bots.TrendBot)
        self.fill_proposal(bot.propose(self.conn, aid, feed), NOW)
        # The account is almost fully invested in BTC; ETH cannot reuse that cash.
        eth_feed = feed_for("ETH/USD", [3000 + i for i in range(80)] + [3100], width=1)
        proposal = bots.TrendBot("eth", "ETH/USD").propose(self.conn, aid, eth_feed)
        if proposal is not None:
            remaining = self.conn.execute("SELECT remaining_cents FROM remaining_budget WHERE account_id=?",
                                          (aid,)).fetchone()[0]
            self.assertLessEqual(proposal["quantity"] * proposal["margin_per_unit_cents"], remaining)

    def test_jpy_placeholder_fee_uses_point_conversion(self):
        aid = sp.create_forex_paper_account(self.conn, pairs=("USD_JPY",), now=NOW)
        proposal = dict(order_uid="offline-jpy", account_id=aid, proposed_by="offline", instrument="USD_JPY",
                        side="buy", quantity=100, entry_price=150, stop_price=149, leverage=None,
                        margin_per_unit_cents=200, risk_cents=100, reasoning="offline fee check")
        fill = self.fill_proposal(proposal, NOW)
        self.assertEqual(fill["fee_cents"], round(fill["price"] * 100 * .007 * 2 / 100))

    def test_low_price_crypto_rounding_cannot_overspend_or_reuse_invested_cash(self):
        aid = sp.create_crypto_paper_account(self.conn, now=NOW)
        feed = feed_for("DOGE/USD", [.12495] * 80 + [.125], width=.00001)
        proposal = bots.TrendBot("doge", "DOGE/USD").propose(self.conn, aid, feed)
        fill = self.fill_proposal(proposal, NOW)
        exact_cost = fill["price"] * proposal["quantity"] * 100 + fill["fee_cents"]
        self.assertLessEqual(exact_cost, 100000)
        eth_feed = feed_for("ETH/USD", [3000 + i for i in range(80)] + [3100], width=1)
        self.assertIsNone(bots.TrendBot("no-double-spend", "ETH/USD").propose(self.conn, aid, eth_feed))

    def forex_feed(self, bot_type, now=NOW, exit=False):
        prices = [1.1 + i * .0001 for i in range(80)] + ([1.107] if bot_type is bots.PullbackBot else [1.11])
        if exit:
            prices.append(1.112 if bot_type is bots.PullbackBot else 1.10)
        return feed_for("EUR_USD", prices, now=now, width=.0001)

    def test_forex_defaults_fractional_units_precise_stop_and_bps_fees(self):
        for index, bot_type in enumerate((bots.TrendBot, bots.PullbackBot)):
            aid = sp.create_forex_paper_account(self.conn, name=f"forex-test-{index}", now=NOW)
            row = self.conn.execute("SELECT market,mode,platform FROM accounts WHERE id=?", (aid,)).fetchone()
            self.assertEqual(row, ("forex", "paper", "oanda-practice"))
            bot = bot_type("forex", "EUR_USD")
            feed = self.forex_feed(bot_type)
            p = bot.propose(self.conn, aid, feed)
            self.assertIsNotNone(p)
            self.assertEqual(p["quantity"] % 100, 0)
            self.assertLessEqual(p["quantity"] * 200, 100000)
            self.assertNotEqual(p["stop_price"], round(p["stop_price"], 2))
            fill = self.fill_proposal(p, feed.now_ts())
            self.assertEqual(fill["fee_cents"], round(fill["price"] * p["quantity"] * 2 / 100))
            exit_feed = self.forex_feed(bot_type, exit=True)
            self.fill_proposal(bot.propose(self.conn, aid, exit_feed), exit_feed.now_ts())
            self.assertEqual(pb.position_state(self.conn, aid, "EUR_USD")[0], 0)

    def test_forex_weekend_and_rollover_blackout(self):
        aid = sp.create_forex_paper_account(self.conn, now=NOW)
        for bot_type in (bots.TrendBot, bots.PullbackBot):
            for now in ("2026-12-05T15:00:00Z", "2026-12-01T22:30:00Z", "2026-12-04T23:00:00Z"):
                self.assertIsNone(bot_type("fx-guard", "EUR_USD").propose(self.conn, aid, self.forex_feed(bot_type, now)))

    def test_placeholder_specs_preserve_all_futures(self):
        expected = {"MNQ": (.25, 2), "MES": (.25, 5), "MYM": (1, .5),
                    "M2K": (.1, 5), "MGC": (.1, 10), "MCL": (.01, 100)}
        for inst, (tick, point) in expected.items():
            self.assertEqual(instruments.spec(inst), dict(tick=tick, point_value=point, margin_cents=50000, fee_cents=50))
        self.assertEqual(instruments.spec("USD_JPY")["point_value"], .007)
        self.assertEqual(instruments.spec("DOGE/USD")["step"], 1.0)

    def test_account_helpers_validate_before_writing(self):
        for fn, kwargs in ((sp.create_crypto_paper_account, dict(instruments=("PEPE/USD",))),
                            (sp.create_forex_paper_account, dict(pairs=("BAD",)))):
            with self.assertRaises(ValueError):
                fn(self.conn, **kwargs)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], 0)

    def test_init_cli_is_idempotent_and_creates_no_orders(self):
        # The CLI owns disposal; this fixture owns the underlying in-memory DB.
        owner = self.conn
        class Proxy:
            def __getattr__(self, name):
                return getattr(owner, name)
            def close(self):
                pass
            def __enter__(self):
                owner.__enter__()
                return self
            def __exit__(self, *args):
                return owner.__exit__(*args)
        for command in (["service.py", "init-crypto"], ["service.py", "init-forex", "EUR_USD,GBP_USD"]):
            with patch.object(sp, "init_db", return_value=Proxy()), contextlib.redirect_stdout(io.StringIO()):
                service.main(command)
                service.main(command)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], 2)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 0)

    def test_fetch_cli_reports_health_without_opening_database_or_ordering(self):
        for command, name, payload in ((["service.py", "fetch-crypto"], "fetch_alpaca_crypto_bars", {"BTC/USD": [bar()]}),
                                       (["service.py", "fetch-forex", "EUR_USD"], "fetch_oanda_forex_bars", {"EUR_USD": [bar()]})):
            with patch.object(feeds, name, return_value=payload), patch.object(sp, "init_db") as init:
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    service.main(command)
                init.assert_not_called()
                self.assertIn("health=ok", output.getvalue())
                self.assertIn("Zero orders placed", output.getvalue())


if __name__ == "__main__":
    unittest.main()
