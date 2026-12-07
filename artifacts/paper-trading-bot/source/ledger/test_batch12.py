"""Batch 12 offline tests: IncrementalDatabentoFeed, unified paper-runner, and start_prod.sh syntax."""
import json
import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import databento_feed as df
import ledger_chain as lc
import runner as rn
import service
import setup_paper as sp


class _FakeResponse:
    def __init__(self, body):
        self._data = body.encode("utf-8") if isinstance(body, str) else body

    def read(self, n=-1):
        return self._data if n is None or n < 0 else self._data[:n]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _make_pullback_series(n=45, *, start_ts="2026-01-05T00:00:00Z", step_minutes=30, base=100.0):
    """Build a deterministic series that trends up strongly then dips on the last bar to trigger PullbackBot BUY."""
    t = datetime.fromisoformat(start_ts.replace("Z", "+00:00")).astimezone(timezone.utc)
    bars = []
    price = float(base)
    for i in range(n - 1):
        o = price
        c = round(price + 0.5, 4)
        h = round(max(o, c) + 0.4, 4)
        l = round(min(o, c) - 0.3, 4)
        bars.append({"ts": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "o": o, "h": h, "l": l, "c": c})
        price = c
        t += timedelta(minutes=step_minutes)
    # Final bar dips sharply below fast EMA - 1.0 * ATR while fast EMA > slow EMA
    o = price
    c = round(price - 3.5, 4)
    h = round(o + 0.2, 4)
    l = round(c - 0.2, 4)
    bars.append({"ts": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "o": o, "h": h, "l": l, "c": c})
    return bars


def _bars_to_databento_csv(bars, instrument_id="1001"):
    lines = ["ts_event,instrument_id,open,high,low,close,volume"]
    for b in bars:
        ts_ns = b["ts"].replace("Z", ".000000000Z")
        lines.append(f"{ts_ns},{instrument_id},{b['o']},{b['h']},{b['l']},{b['c']},100")
    return "\n".join(lines) + "\n"


class IncrementalDatabentoFeedTests(unittest.TestCase):
    def setUp(self):
        self.conn = sp.init_db(":memory:")

    def tearDown(self):
        self.conn.close()

    def test_dataset_range_and_incremental_fetch_never_refetches_old_bars(self):
        seed_bars = [
            {"ts": "2026-01-05T14:00:00Z", "o": 20000.0, "h": 20005.0, "l": 19998.0, "c": 20002.0},
            {"ts": "2026-01-05T14:01:00Z", "o": 20002.0, "h": 20008.0, "l": 20000.0, "c": 20006.0},
        ]
        inc_bars = [
            {"ts": "2026-01-05T14:30:00Z", "o": 20006.0, "h": 20015.0, "l": 20004.0, "c": 20012.0},
        ]
        state = {"range_end": "2026-01-05T14:01:00Z", "csv": _bars_to_databento_csv(seed_bars)}
        calls = []

        def fake_opener(req, timeout=None):
            body = req.data.decode("utf-8") if req.data else ""
            calls.append((req.full_url, body))
            if req.full_url == df.DATASET_RANGE_URL:
                return _FakeResponse(json.dumps({"start": "2020-01-01T00:00:00.000000000Z", "end": state["range_end"]}))
            if req.full_url == df.COST_URL:
                return _FakeResponse("0.02")
            if req.full_url == df.RANGE_URL:
                return _FakeResponse(state["csv"])
            raise AssertionError(f"unexpected URL {req.full_url}")

        clock_val = [1000.0]
        feed = df.IncrementalDatabentoFeed(
            self.conn,
            symbols_map={"MNQ": "MNQ.c.0"},
            resample_minutes=30,
            fetch_interval_seconds=1800,
            api_key="db-key",
            opener=fake_opener,
            clock=lambda: clock_val[0],
        )

        # Poll 1: initial seed
        self.assertTrue(feed.advance())
        self.assertEqual([u for u, _ in calls], [df.DATASET_RANGE_URL, df.COST_URL, df.RANGE_URL])
        self.assertEqual(len(feed.history("MNQ")), 1)
        self.assertEqual(feed.now_ts(), "2026-01-05T14:00:00Z")

        # Poll 2 (throttled: only 60s elapsed) -> zero API calls
        calls.clear()
        clock_val[0] += 60.0
        self.assertFalse(feed.advance())
        self.assertEqual(calls, [])

        # Poll 3 (after interval, but dataset_range end unchanged) -> skips cost & get_range
        clock_val[0] += 1800.0
        self.assertFalse(feed.advance())
        self.assertEqual([u for u, _ in calls], [df.DATASET_RANGE_URL])

        # Poll 4 (after interval, dataset_range advances) -> fetches ONLY start = last_raw_ts + 1s
        calls.clear()
        clock_val[0] += 1800.0
        state["range_end"] = "2026-01-05T14:30:00Z"
        state["csv"] = _bars_to_databento_csv(inc_bars)
        self.assertTrue(feed.advance())
        self.assertEqual([u for u, _ in calls], [df.DATASET_RANGE_URL, df.COST_URL, df.RANGE_URL])
        range_body = calls[2][1]
        self.assertIn("start=2026-01-05T14%3A01%3A01Z", range_body)
        self.assertEqual(len(feed.history("MNQ")), 2)
        self.assertEqual(feed.now_ts(), "2026-01-05T14:30:00Z")

    def test_refuses_when_per_fetch_or_daily_cost_exceeded(self):
        # Case A: per-fetch cost exceeds seed cap (0.25) -> never calls timeseries.get_range
        calls = []

        def expensive_seed(req, timeout=None):
            calls.append(req.full_url)
            if req.full_url == df.DATASET_RANGE_URL:
                return _FakeResponse(json.dumps({"start": "2020-01-01T00:00:00Z", "end": "2026-01-05T14:30:00Z"}))
            if req.full_url == df.COST_URL:
                return _FakeResponse("0.40")
            raise AssertionError("timeseries.get_range must NOT be called when over per-fetch cap")

        feed_a = df.IncrementalDatabentoFeed(
            self.conn,
            symbols_map={"MNQ": "MNQ.c.0"},
            max_cost_per_fetch_usd=0.05,
            max_daily_cost_usd=0.25,
            api_key="db-key",
            opener=expensive_seed,
        )
        self.assertFalse(feed_a.advance())
        self.assertEqual(calls, [df.DATASET_RANGE_URL, df.COST_URL])

        # Case B: daily spend already at $0.23 in log_events; next $0.04 fetch exceeds $0.25 daily cap
        self.conn.execute(
            "INSERT INTO log_events (ts, actor, kind, reasoning, detail) VALUES (?,?,?,?,?)",
            (lc.utc_now(), "databento", "note", "earlier fetch", json.dumps({"cost_usd": 0.23})),
        )
        self.conn.commit()
        calls_b = []

        def daily_cap_opener(req, timeout=None):
            calls_b.append(req.full_url)
            if req.full_url == df.DATASET_RANGE_URL:
                return _FakeResponse(json.dumps({"start": "2020-01-01T00:00:00Z", "end": "2026-01-05T15:00:00Z"}))
            if req.full_url == df.COST_URL:
                return _FakeResponse("0.04")
            raise AssertionError("timeseries.get_range must NOT be called when over daily cap")

        feed_b = df.IncrementalDatabentoFeed(
            self.conn,
            symbols_map={"MNQ": "MNQ.c.0"},
            max_cost_per_fetch_usd=0.05,
            max_daily_cost_usd=0.25,
            api_key="db-key",
            opener=daily_cap_opener,
        )
        self.assertFalse(feed_b.advance())
        self.assertEqual(calls_b, [df.DATASET_RANGE_URL, df.COST_URL])


class UnifiedPaperRunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = sp.init_db(":memory:")
        self.hb = str(Path(self.tmp.name) / "heartbeat.json")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_refuses_without_keys_and_refuses_meme_coins_and_live_accounts(self):
        with patch.dict(
            os.environ,
            {"ALPACA_CRYPTO_API_KEY": "", "ALPACA_CRYPTO_SECRET_KEY": "", "DATABENTO_API_KEY": ""},
            clear=False,
        ):
            with self.assertRaises(RuntimeError):
                service.build_paper_runner(self.conn, heartbeat_path=self.hb)

        # Meme coin refused
        with self.assertRaises(ValueError):
            service.build_paper_runner(
                self.conn,
                enable_crypto=True,
                enable_futures=False,
                crypto_symbols="PEPE/USD",
                crypto_fetch_fn=lambda: {},
                heartbeat_path=self.hb,
            )

        # Live account refused
        self.conn.execute(
            "INSERT INTO accounts (name, market, mode, platform, created_ts) VALUES (?,?,?,?,?)",
            ("live-mnq", "futures", "live", "broker", lc.utc_now()),
        )
        self.conn.commit()
        with self.assertRaises(RuntimeError):
            service.build_paper_runner(
                self.conn,
                enable_crypto=False,
                enable_futures=True,
                databento_opener=lambda req, timeout=None: _FakeResponse("{}"),
                databento_api_key="db-key",
                heartbeat_path=self.hb,
            )

    def test_creates_accounts_starts_paused_writes_heartbeat_and_fills_both_after_resume(self):
        # Prepare pullback-triggering bars for both Crypto (BTC/USD) and Futures (MNQ)
        crypto_bars_1 = _make_pullback_series(45, start_ts="2026-01-05T00:00:00Z", step_minutes=60, base=100.0)
        crypto_bars_2 = crypto_bars_1 + [{
            "ts": "2026-01-06T21:00:00Z",
            "o": crypto_bars_1[-1]["c"],
            "h": crypto_bars_1[-1]["c"] + 0.3,
            "l": crypto_bars_1[-1]["c"] - 3.5,
            "c": round(crypto_bars_1[-1]["c"] - 3.0, 4),
        }]
        crypto_phase = [0]

        def fake_crypto_fetch():
            return {"BTC/USD": crypto_bars_1 if crypto_phase[0] == 0 else crypto_bars_2}

        fut_bars_1 = _make_pullback_series(45, start_ts="2026-01-05T00:00:00Z", step_minutes=30, base=20000.0)
        fut_next_bar = [{
            "ts": "2026-01-05T22:30:00Z",
            "o": fut_bars_1[-1]["c"],
            "h": fut_bars_1[-1]["c"] + 0.5,
            "l": fut_bars_1[-1]["c"] - 4.0,
            "c": round(fut_bars_1[-1]["c"] - 3.5, 4),
        }]
        fut_phase = [0]

        def fake_db_opener(req, timeout=None):
            if req.full_url == df.DATASET_RANGE_URL:
                end = fut_bars_1[-1]["ts"] if fut_phase[0] == 0 else fut_next_bar[-1]["ts"]
                return _FakeResponse(json.dumps({"start": "2020-01-01T00:00:00Z", "end": end}))
            if req.full_url == df.COST_URL:
                return _FakeResponse("0.01")
            if req.full_url == df.RANGE_URL:
                bars = fut_bars_1 if fut_phase[0] == 0 else fut_next_bar
                return _FakeResponse(_bars_to_databento_csv(bars))
            raise AssertionError(f"unexpected URL {req.full_url}")

        clock_val = [100.0]
        unified = service.build_paper_runner(
            self.conn,
            enable_crypto=True,
            enable_futures=True,
            crypto_symbols="BTC/USD",
            crypto_bot="pullback",
            futures_symbols="MNQ",
            futures_bot="pullback",
            futures_resample_min=30,
            crypto_fetch_fn=fake_crypto_fetch,
            databento_opener=fake_db_opener,
            databento_api_key="db-key",
            databento_fetch_interval=1800,
            databento_clock=lambda: clock_val[0],
            heartbeat_path=self.hb,
            notify=lambda *a, **k: None,
        )

        # Verify both paper accounts were created with expected simulated starting balances
        accts = {
            name: (aid, market, mode)
            for aid, name, market, mode in self.conn.execute("SELECT id, name, market, mode FROM accounts").fetchall()
        }
        self.assertIn("crypto-paper", accts)
        self.assertIn("futures-paper", accts)
        self.assertEqual(accts["crypto-paper"][2], "paper")
        self.assertEqual(accts["futures-paper"][2], "paper")
        c_bal = self.conn.execute(
            "SELECT SUM(amount_cents) FROM entries WHERE account_id = ?", (accts["crypto-paper"][0],)
        ).fetchone()[0]
        f_bal = self.conn.execute(
            "SELECT SUM(amount_cents) FROM entries WHERE account_id = ?", (accts["futures-paper"][0],)
        ).fetchone()[0]
        self.assertEqual(c_bal, 100_000)
        self.assertEqual(f_bal, 5_000_000)

        # Startup MUST pause the system -> zero orders placed on cycle 1
        unified.startup()
        self.assertTrue(unified.paused())
        rep1 = unified.cycle()
        self.assertIsNone(rep1["last_error"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 0)

        # Heartbeat is fresh and passes check_heartbeat
        ok, age = rn.check_heartbeat(self.conn, self.hb)
        self.assertTrue(ok)
        self.assertIsNotNone(age)

        # Resume on dashboard -> next bar triggers BOTH Futures and Crypto paper fills inside paper_broker
        self.conn.execute(
            "INSERT INTO instructions (ts, account_id, kind, payload, issued_by) VALUES (?,?,?,?,?)",
            (lc.utc_now(), None, "resume", "{}", "user"),
        )
        self.conn.commit()
        self.assertFalse(unified.paused())

        crypto_phase[0] = 1
        fut_phase[0] = 1
        clock_val[0] += 1800.0
        rep2 = unified.cycle()
        self.assertIsNone(rep2["last_error"])
        self.assertTrue(rep2["runners"]["crypto"]["advanced"])
        self.assertTrue(rep2["runners"]["futures"]["advanced"])

        filled_insts = {
            row[0]
            for row in self.conn.execute(
                "SELECT o.instrument FROM fills f JOIN orders o ON o.id = f.order_id"
            ).fetchall()
        }
        self.assertIn("BTC/USD", filled_insts)
        self.assertIn("MNQ", filled_insts)

    def test_one_feed_error_does_not_stop_the_other_and_crypto_alias_builds(self):
        bars = _make_pullback_series(45, start_ts="2026-01-05T00:00:00Z", step_minutes=60, base=100.0)

        def broken_db(req, timeout=None):
            raise RuntimeError("simulated network outage")

        unified = service.build_paper_runner(
            self.conn,
            enable_crypto=True,
            enable_futures=True,
            crypto_symbols="BTC/USD",
            futures_symbols="MNQ",
            crypto_fetch_fn=lambda: {"BTC/USD": bars},
            databento_opener=broken_db,
            databento_api_key="db-key",
            heartbeat_path=self.hb,
            notify=lambda *a, **k: None,
        )
        unified.startup()
        rep = unified.cycle()
        self.assertIn("error", rep["runners"]["futures"])
        self.assertTrue(rep["runners"]["crypto"]["advanced"])
        ok, _ = rn.check_heartbeat(self.conn, self.hb)
        self.assertTrue(ok)

        # crypto-runner alias (crypto only)
        with patch.object(sp, "init_db", return_value=sp.init_db(":memory:")), \
                patch.object(service, "build_paper_runner") as build_mock:
            build_mock.return_value.run_forever.return_value = None
            service.main(["service.py", "crypto-runner"])
            self.assertEqual(build_mock.call_args.kwargs, {"enable_crypto": True, "enable_futures": False})

    def test_start_prod_sh_syntax_is_valid(self):
        script = Path(__file__).resolve().parent / "start_prod.sh"
        res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == "__main__":
    unittest.main()
