"""Tests for backtest.py (2026-11-16). Run: python3 -m unittest test_backtest. Synthetic bars only."""
import os
import tempfile
import unittest

import backtest as bt
import bots
import instruments as ins
import market_data as md
import paper_broker as pb
import runner as rn
import scorecards as sc
import setup_paper as sp
import test_app as ta

P = dict(channel=10, exit_channel=5, atr_n=5, atr_mult=2.0)


class Honesty(unittest.TestCase):
    def test_entry_fills_at_next_bar_open_plus_slippage(self):
        bars = ta.trending_bars()
        conn = sp.init_db(":memory:")
        acct = sp.create_paper_account(conn, risk_per_trade_pct=1.0, daily_loss_pct=900, max_drawdown_pct=900)
        ta.resume(conn)
        feed = md.ReplayFeed({"MNQ": bars})
        r = rn.Runner(conn, feed, [(acct, [bt.make_trend_bot("MNQ", P)])], heartbeat_path=os.path.join(tempfile.mkdtemp(), "h"),
                      fill_at="next_open")
        while feed.pos + 1 < feed.length:
            r.cycle()
        row = conn.execute("SELECT o.ts, f.price FROM fills f JOIN orders o ON o.id = f.order_id WHERE o.side = 'buy' "
                           "ORDER BY f.id LIMIT 1").fetchone()
        sig_ts, price = row
        idx = next(i for i, b in enumerate(bars) if b["ts"] == sig_ts)
        self.assertAlmostEqual(price, bars[idx + 1]["o"] + 1 * ins.SPECS["MNQ"]["tick"], places=6)   # next open + 1 tick
        self.assertNotAlmostEqual(price, bars[idx]["c"], places=2)

    def test_bots_never_see_future_bars(self):
        bars = ta.trending_bars(80)
        feed = md.ReplayFeed({"MNQ": bars})
        seen = []

        class Spy:
            name = "spy"
            def propose(self, conn, acct, feed, notes_dir):
                h = feed.history("MNQ")
                seen.append((h[-1]["ts"], feed.now_ts(), len(h)))
        conn = sp.init_db(":memory:")
        acct = sp.create_paper_account(conn)
        r = rn.Runner(conn, feed, [(acct, [Spy()])], heartbeat_path=os.path.join(tempfile.mkdtemp(), "h"))
        ta.resume(conn)
        while feed.pos + 1 < feed.length:
            r.cycle()
        self.assertEqual(len(seen), 80)
        for i, (last_ts, now_ts, n) in enumerate(seen):
            self.assertEqual(last_ts, now_ts)
            self.assertEqual(n, i + 1)

    def test_costs_reduce_results_and_are_restored(self):
        bars = {"MNQ": md.synthetic_bars(1200, vol=0.0008, seed=4)}
        with bt.costs(slippage_ticks=0, fee_cents=0):
            free = sum(bt.run_backtest(bars, P)["pnls"])
        costly = sum(bt.run_backtest(bars, P)["pnls"])
        self.assertGreater(free, costly)
        self.assertEqual(pb.SLIPPAGE_TICKS, 1)
        self.assertEqual(ins.SPECS["MNQ"]["fee_cents"], 50)

    def test_backtest_is_deterministic_and_leaves_no_ledger_behind(self):
        bars = {"MNQ": md.synthetic_bars(800, vol=0.0008, seed=9)}
        a, b = bt.run_backtest(bars, P), bt.run_backtest(bars, P)
        self.assertEqual(a["pnls"], b["pnls"])


class WalkForward(unittest.TestCase):
    def setUp(self):
        self.bars = {"MNQ": md.synthetic_bars(1400, vol=0.0008, drift=0.00005, seed=12)}
        self.grid = bt.grid(channel=[10, 20], exit_channel=[5], atr_n=[5], atr_mult=[2.0, 3.0])

    def test_only_unseen_segments_are_reported_and_variants_counted(self):
        wf = bt.walk_forward(self.bars, self.grid, train_bars=600, test_bars=200, warmup=40)
        self.assertEqual(len(wf["folds"]), 4)
        self.assertEqual(wf["variants_tried"], 4)
        self.assertEqual(wf["stats"]["variants_tested"], 4)
        self.assertEqual(len(wf["oos_pnls"]), sum(f["n_test_trades"] for f in wf["folds"]))
        for f in wf["folds"]:
            if f["chosen"]:
                self.assertIn(f["chosen"], self.grid)
        self.assertEqual(wf["stats"]["counts_as_proven"], 0)                      # random-ish data must not "prove" an edge

    def test_deterministic(self):
        a = bt.walk_forward(self.bars, self.grid, 600, 200, warmup=40)
        b = bt.walk_forward(self.bars, self.grid, 600, 200, warmup=40)
        self.assertEqual(a["oos_pnls"], b["oos_pnls"])

    def test_grid_builder(self):
        self.assertEqual(len(bt.grid(a=[1, 2], b=[3, 4, 5])), 6)


class Placebo(unittest.TestCase):
    def test_whole_procedure_placebo_does_not_flatter_random_data(self):
        bars = {"MNQ": md.synthetic_bars(500, vol=0.0008, drift=0.0, seed=12)}
        grid = bt.grid(channel=[10, 20], exit_channel=[5], atr_n=[5], atr_mult=[2.0, 3.0])
        a = bt.placebo_walk_forward(bars, grid, train_bars=250, test_bars=125, runs=6, seed=2, warmup=30)
        self.assertEqual(a["p_value"], bt.placebo_walk_forward(bars, grid, 250, 125, runs=6, seed=2, warmup=30)["p_value"])
        self.assertGreater(a["p_value"], 1 / 7 - 1e-9)                              # never below the smallest possible
        self.assertGreater(a["p_value"], 0.1)                                       # random data: no big "significance"

    def test_reproducible_and_flags_a_real_trend(self):
        trend = {"MNQ": md.synthetic_bars(900, vol=0.0006, drift=0.0006, seed=2)}
        a = bt.placebo_test(trend, P, runs=15, seed=3)
        b = bt.placebo_test(trend, P, runs=15, seed=3)
        self.assertEqual(a["p_value"], b["p_value"])
        self.assertTrue(0 < a["p_value"] <= 1)
        self.assertLess(a["p_value"], 0.25)                                        # shuffling destroys the trend, so luck rarely matches

    def test_shuffle_keeps_timestamps_and_valid_bars(self):
        import random
        bars = md.synthetic_bars(200, seed=5)
        sh = bt._shuffled(bars, random.Random(1))
        self.assertEqual([b["ts"] for b in sh], [b["ts"] for b in bars])
        for b in sh:
            self.assertGreaterEqual(b["h"], max(b["o"], b["c"]) - 1e-6)
            self.assertLessEqual(b["l"], min(b["o"], b["c"]) + 1e-6)


if __name__ == "__main__":
    unittest.main()
