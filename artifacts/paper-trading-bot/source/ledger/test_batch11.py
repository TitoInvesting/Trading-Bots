"""Batch 11 offline tests: Databento cost-capped CME downloader, resampler, auto-loader, and CLI."""
import base64
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import backtest
import databento_feed as df
import market_data as md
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


class DatabentoFeedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = sp.init_db(":memory:")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_estimate_cost_uses_basic_auth_header_and_not_url(self):
        captured = []

        def fake_opener(req, timeout=None):
            captured.append((req, timeout))
            return _FakeResponse("0.2750")

        secret = "db-test-secret-key-999"
        cost = df.estimate_cost(
            "MNQ.c.0", "ohlcv-1m", "2026-01-01", "2026-01-31",
            api_key=secret, opener=fake_opener, timeout=15,
        )
        self.assertAlmostEqual(cost, 0.275)
        self.assertEqual(len(captured), 1)
        req, timeout = captured[0]
        self.assertEqual(timeout, 15)
        self.assertEqual(req.full_url, df.COST_URL)
        self.assertNotIn(secret, req.full_url)
        expected_auth = "Basic " + base64.b64encode(f"{secret}:".encode()).decode("ascii")
        self.assertEqual(req.get_header("Authorization"), expected_auth)
        body = req.data.decode("utf-8")
        self.assertNotIn(secret, body)
        self.assertIn("symbols=MNQ.c.0", body)
        self.assertIn("dataset=GLBX.MDP3", body)
        self.assertIn("stype_in=continuous", body)

    def test_missing_api_key_raises_runtime_error(self):
        with patch.dict(os.environ, {"DATABENTO_API_KEY": ""}, clear=False):
            with self.assertRaises(RuntimeError):
                df.estimate_cost("MNQ.c.0", "ohlcv-1m", "2026-01-01", "2026-01-02")

    def test_fetch_and_save_hard_cost_gate_blocks_timeseries_call(self):
        urls = []

        def fake_opener(req, timeout=None):
            urls.append(req.full_url)
            if req.full_url == df.COST_URL:
                return _FakeResponse("2.50")
            raise AssertionError("timeseries.get_range must NOT be called when cost > max_cost_usd")

        out_csv = Path(self.tmp.name) / "blocked.csv"
        with self.assertRaises(ValueError) as ctx:
            df.fetch_and_save(
                self.conn,
                instrument="MNQ",
                databento_symbol="MNQ.c.0",
                schema="ohlcv-1m",
                start="2026-01-01",
                end="2026-03-01",
                out_csv=str(out_csv),
                max_cost_usd=1.00,
                api_key="db-key",
                opener=fake_opener,
            )
        self.assertIn("2.5000", str(ctx.exception))
        self.assertEqual(urls, [df.COST_URL])
        self.assertFalse(out_csv.exists())
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM log_events WHERE actor='databento'").fetchone()[0],
            0,
        )

    def test_parse_databento_csv_strips_nanoseconds_and_back_adjusts_roll(self):
        # Contract 1001 closes at 20010.00, then rolls to contract 1002 opening at 20160.00 (+150.00 jump).
        # Also includes out-of-order row and two bad rows (negative price & bad timestamp).
        sample_csv = "\n".join([
            "ts_event,rtype,publisher_id,instrument_id,open,high,low,close,volume",
            "2026-03-13T14:31:00.987654321Z,33,1,1001,20005.00,20012.00,20004.00,20010.00,50",
            "2026-03-13T14:30:00.000000000Z,33,1,1001,20000.00,20006.00,19999.00,20005.00,40",
            "2026-03-13T14:32:00.123456789Z,33,1,1002,20160.00,20170.00,20155.00,20165.00,60",
            "2026-03-13T14:33:00.000000000Z,33,1,1002,20165.00,20172.00,20162.00,20170.00,55",
            "2026-03-13T14:34:00.000000000Z,33,1,1002,-5.0,10.0,-10.0,1.0,1",
            "not-a-timestamp,33,1,1002,20170.0,20171.0,20169.0,20170.5,1",
        ])
        parsed = df.parse_databento_csv(sample_csv, back_adjust=True)
        self.assertEqual(parsed["bad"], 2)
        bars = parsed["bars"]
        self.assertEqual(len(bars), 4)
        self.assertEqual(
            [b["ts"] for b in bars],
            [
                "2026-03-13T14:30:00Z",
                "2026-03-13T14:31:00Z",
                "2026-03-13T14:32:00Z",
                "2026-03-13T14:33:00Z",
            ],
        )
        # Delta = 20160 - 20010 = +150.0 applied to bars 0 and 1
        self.assertEqual(len(parsed["rolls"]), 1)
        self.assertEqual(
            parsed["rolls"][0],
            {"ts": "2026-03-13T14:32:00Z", "from_id": "1001", "to_id": "1002", "delta": 150.0},
        )
        self.assertAlmostEqual(bars[0]["o"], 20150.0)
        self.assertAlmostEqual(bars[0]["c"], 20155.0)
        self.assertAlmostEqual(bars[1]["c"], bars[2]["o"])  # seamless across the roll
        self.assertAlmostEqual(bars[2]["o"], 20160.0)
        self.assertAlmostEqual(bars[3]["c"], 20170.0)

    def test_resample_bars_5m_and_30m(self):
        bars = []
        # 30 one-minute bars from 14:00 to 14:29 plus 2 bars at 14:30-14:31
        for m in range(32):
            base = 100.0 + m
            bars.append({
                "ts": f"2026-01-05T14:{m:02d}:00Z",
                "o": base,
                "h": base + 2.0,
                "l": base - 1.0,
                "c": base + 0.5,
            })

        r5 = df.resample_bars(bars, 5)
        self.assertEqual(len(r5), 7)  # 14:00, 14:05, 14:10, 14:15, 14:20, 14:25, 14:30
        self.assertEqual(r5[0]["ts"], "2026-01-05T14:00:00Z")
        self.assertEqual(r5[0]["o"], 100.0)
        self.assertEqual(r5[0]["h"], 106.0)   # bar 4 high = 104 + 2
        self.assertEqual(r5[0]["l"], 99.0)    # bar 0 low = 100 - 1
        self.assertEqual(r5[0]["c"], 104.5)   # bar 4 close = 104 + 0.5
        self.assertEqual(r5[-1]["ts"], "2026-01-05T14:30:00Z")
        self.assertEqual(r5[-1]["o"], 130.0)
        self.assertEqual(r5[-1]["c"], 131.5)

        r30 = df.resample_bars(bars, 30)
        self.assertEqual(len(r30), 2)
        self.assertEqual(r30[0]["ts"], "2026-01-05T14:00:00Z")
        self.assertEqual(r30[0]["o"], 100.0)
        self.assertEqual(r30[0]["h"], 131.0)  # bar 29 high = 129 + 2
        self.assertEqual(r30[0]["l"], 99.0)
        self.assertEqual(r30[0]["c"], 129.5)
        self.assertEqual(r30[1]["ts"], "2026-01-05T14:30:00Z")
        self.assertEqual(r30[1]["o"], 130.0)
        self.assertEqual(r30[1]["c"], 131.5)

        with self.assertRaises(ValueError):
            df.resample_bars(bars, 7)

    def test_fetch_and_save_end_to_end_logs_event_and_loads_with_auto_loader(self):
        sample_csv = "\n".join([
            "ts_event,instrument_id,open,high,low,close,volume",
            "2026-01-05T14:00:00.000000000Z,101,20000,20005,19998,20002,10",
            "2026-01-05T14:01:00.000000000Z,101,20002,20008,20000,20006,12",
            "2026-01-05T14:05:00.000000000Z,101,20006,20012,20004,20010,15",
        ])
        calls = []

        def fake_opener(req, timeout=None):
            calls.append(req.full_url)
            if req.full_url == df.COST_URL:
                return _FakeResponse("0.12")
            if req.full_url == df.RANGE_URL:
                body = req.data.decode("utf-8")
                self.assertIn("encoding=csv", body)
                self.assertIn("pretty_px=true", body)
                self.assertIn("pretty_ts=true", body)
                return _FakeResponse(sample_csv)
            raise AssertionError(f"unexpected url {req.full_url}")

        out_csv = Path(self.tmp.name) / "mnq_5m.csv"
        res = df.fetch_and_save(
            self.conn,
            instrument="MNQ",
            databento_symbol="MNQ.c.0",
            schema="ohlcv-1m",
            start="2026-01-05",
            end="2026-01-06",
            out_csv=str(out_csv),
            max_cost_usd=1.00,
            resample_minutes=5,
            api_key="db-key",
            opener=fake_opener,
        )
        self.assertEqual(calls, [df.COST_URL, df.RANGE_URL])
        self.assertAlmostEqual(res["cost_usd"], 0.12)
        self.assertEqual(res["raw_bars"], 3)
        self.assertEqual(res["saved_bars"], 2)
        self.assertEqual(res["bad"], 0)
        self.assertTrue(out_csv.exists())

        # Verify load_bars_auto reads our saved standard CSV cleanly
        loaded, bad = md.load_bars_auto(out_csv, "MNQ")
        self.assertEqual(bad, 0)
        self.assertEqual(len(loaded["MNQ"]), 2)
        self.assertEqual(loaded["MNQ"][0]["ts"], "2026-01-05T14:00:00Z")
        self.assertEqual(loaded["MNQ"][0]["h"], 20008.0)
        self.assertEqual(loaded["MNQ"][1]["ts"], "2026-01-05T14:05:00Z")

        # Verify append-only log_events entry
        row = self.conn.execute(
            "SELECT actor, kind, detail FROM log_events WHERE actor='databento'"
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "databento")
        self.assertEqual(row[1], "note")
        detail = json.loads(row[2])
        self.assertEqual(detail["instrument"], "MNQ")
        self.assertEqual(detail["raw_bars"], 3)
        self.assertEqual(detail["saved_bars"], 2)
        self.assertAlmostEqual(detail["cost_usd"], 0.12)

    def test_load_bars_auto_reads_standard_csv_without_header(self):
        path = Path(self.tmp.name) / "noheader.csv"
        path.write_text(
            "MNQ,2026-01-05T14:00:00Z,20000,20010,19995,20005\n"
            "MNQ,2026-01-05T14:05:00Z,20005,20015,20000,20012\n",
            encoding="utf-8",
        )
        loaded, bad = md.load_bars_auto(path, "MNQ")
        self.assertEqual(bad, 0)
        self.assertEqual(len(loaded["MNQ"]), 2)
        self.assertEqual(loaded["MNQ"][1]["c"], 20012.0)

    def test_cli_eval_sim_and_holdout_support_trend_and_pullback(self):
        bars = {"MNQ": md.synthetic_bars(150, start_price=20000.0, vol=0.002, seed=7)}
        csv_path = Path(self.tmp.name) / "mnq.csv"
        df.save_bars_csv(csv_path, "MNQ", bars["MNQ"])

        # eval-sim: default trend, explicit fee+trend, omitted fee+pullback, explicit fee+pullback
        for extra, expected_bot, expected_fee in (
            ([], "trend", None),
            (["150", "trend"], "trend", 15000),
            (["pullback"], "pullback", None),
            (["150", "pullback"], "pullback", 15000),
        ):
            with self.subTest(cmd="eval-sim", extra=extra), \
                    patch("backtest.run_backtest", return_value={"trips": []}) as run_bt, \
                    patch("prop_eval_sim.simulate", return_value={"ok": True}) as sim, \
                    patch("prop_eval_sim.lines", return_value=["sim ok"]), \
                    contextlib.redirect_stdout(io.StringIO()):
                service.main(["service.py", "eval-sim", str(csv_path), "MNQ"] + extra)
                if expected_bot == "pullback":
                    self.assertIs(run_bt.call_args.kwargs.get("make_bot"), backtest.make_pullback_bot)
                else:
                    self.assertEqual(run_bt.call_args.args[1]["channel"], 20)
                self.assertEqual(sim.call_args.kwargs["fee_cents"], expected_fee)

        # holdout: default trend and explicit pullback
        for extra, expected_bot in (([], "trend"), (["trend"], "trend"), (["pullback"], "pullback")):
            with self.subTest(cmd="holdout", extra=extra), \
                    patch.object(sp, "init_db", return_value=sp.init_db(":memory:")), \
                    patch("backtest.holdout_test", return_value={"passed": False}) as ht, \
                    patch("backtest.holdout_lines", return_value=["holdout ok"]), \
                    contextlib.redirect_stdout(io.StringIO()):
                service.main(["service.py", "holdout", str(csv_path), "MNQ", f"strat-{expected_bot}"] + extra)
                if expected_bot == "pullback":
                    self.assertIs(ht.call_args.kwargs.get("make_bot"), backtest.make_pullback_bot)
                else:
                    self.assertEqual(ht.call_args.args[2]["channel"], 20)

    def test_cli_resample_csv_and_databento_cost(self):
        bars = [
            {"ts": f"2026-01-05T14:{m:02d}:00Z", "o": 100.0 + m, "h": 101.0 + m, "l": 99.0 + m, "c": 100.5 + m}
            for m in range(10)
        ]
        in_csv = Path(self.tmp.name) / "in_1m.csv"
        out_csv = Path(self.tmp.name) / "out_5m.csv"
        df.save_bars_csv(in_csv, "MNQ", bars)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            service.main(["service.py", "resample-csv", str(in_csv), "MNQ", "5", str(out_csv)])
        loaded, bad = md.load_bars_auto(out_csv, "MNQ")
        self.assertEqual(bad, 0)
        self.assertEqual(len(loaded["MNQ"]), 2)
        self.assertIn("Resampled 10 -> 2", buf.getvalue())

        buf2 = io.StringIO()
        with patch.object(df, "estimate_cost", return_value=0.05) as est, contextlib.redirect_stdout(buf2):
            service.main(["service.py", "databento-cost", "MNQ.c.0", "ohlcv-1m", "2026-01-01", "2026-01-02"])
        est.assert_called_once_with("MNQ.c.0", "ohlcv-1m", "2026-01-01", "2026-01-02")
        self.assertIn("$0.0500", buf2.getvalue())

    def test_cli_databento_fetch_prints_summary_and_rolls(self):
        fake_res = {
            "cost_usd": 0.15,
            "raw_bars": 100,
            "saved_bars": 20,
            "rolls": [{"ts": "2026-03-13T14:32:00Z", "from_id": "1001", "to_id": "1002", "delta": 150.0}],
            "bad": 0,
            "out_csv": "out.csv",
        }
        buf = io.StringIO()
        with patch.object(sp, "init_db", return_value=sp.init_db(":memory:")), \
                patch.object(df, "fetch_and_save", return_value=fake_res) as fetch_fn, \
                contextlib.redirect_stdout(buf):
            service.main([
                "service.py", "databento-fetch", "MNQ", "MNQ.c.0", "ohlcv-1m",
                "2026-01-01", "2026-01-02", "out.csv", "5", "0.50",
            ])
        self.assertEqual(fetch_fn.call_args.kwargs["resample_minutes"], 5)
        self.assertAlmostEqual(fetch_fn.call_args.kwargs["max_cost_usd"], 0.50)
        out = buf.getvalue()
        self.assertIn("$0.1500", out)
        self.assertIn("raw_bars=100", out)
        self.assertIn("saved_bars=20", out)
        self.assertIn("1001 -> 1002", out)

    def test_end_to_end_holdout_and_eval_sim_run_cleanly_for_trend_and_pullback(self):
        bars = {"MNQ": md.synthetic_bars(220, start_price=20000.0, vol=0.003, drift=0.0002, seed=42)}
        csv_path = Path(self.tmp.name) / "mnq_e2e.csv"
        df.save_bars_csv(csv_path, "MNQ", bars["MNQ"])
        db_path = Path(self.tmp.name) / "holdout.db"

        with patch.object(service, "DB", str(db_path)):
            for bot_name in ("trend", "pullback"):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    service.main(["service.py", "holdout", str(csv_path), "MNQ", f"e2e-{bot_name}", bot_name])
                self.assertIn("Holdout test", buf.getvalue())

                buf_eval = io.StringIO()
                with contextlib.redirect_stdout(buf_eval):
                    service.main(["service.py", "eval-sim", str(csv_path), "MNQ", bot_name])
                output = buf_eval.getvalue()
                self.assertTrue("Lucid" in output or "REFUSED:" in output)


if __name__ == "__main__":
    unittest.main()
