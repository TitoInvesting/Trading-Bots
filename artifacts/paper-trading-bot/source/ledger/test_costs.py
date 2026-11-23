"""Tests for the realistic-cost layer (2026-11-19). Run: python3 -m unittest test_costs"""
import unittest

import backtest as bt
import instruments as ins
import market_data as md
import paper_broker as pb

P = dict(channel=10, exit_channel=5, atr_n=5, atr_mult=2.0)
BAR = dict(o=100.0, h=105.0, l=100.0, c=104.0)   # range 5 points = 20 ticks of 0.25


class FillPrice(unittest.TestCase):
    def test_defaults_are_unchanged(self):
        self.assertEqual(pb.fill_price("buy", 100.0, "MNQ"), 100.25)
        self.assertEqual(pb.fill_price("sell", 100.0, "MNQ", bar=BAR, stop=True), 99.75)

    def test_stop_extra_ticks_only_on_stops(self):
        with bt.costs(stop_extra_ticks=2):
            self.assertEqual(pb.fill_price("sell", 100.0, "MNQ", stop=True), 100.0 - 3 * 0.25)
            self.assertEqual(pb.fill_price("sell", 100.0, "MNQ"), 100.0 - 0.25)

    def test_wild_bars_slip_more(self):
        with bt.costs(vol_slip_bar_ticks=10):      # 20 ticks of range -> 2 extra ticks
            self.assertEqual(pb.fill_price("buy", 100.0, "MNQ", bar=BAR), 100.0 + 3 * 0.25)
            calm = dict(o=100.0, h=100.5, l=100.0, c=100.25)   # 2 ticks of range -> 0 extra
            self.assertEqual(pb.fill_price("buy", 100.0, "MNQ", bar=calm), 100.25)

    def test_settings_restored_after_context(self):
        with bt.costs(slippage_ticks=3, stop_extra_ticks=2, vol_slip_bar_ticks=5, fee_cents=9):
            pass
        self.assertEqual((pb.SLIPPAGE_TICKS, pb.STOP_EXTRA_TICKS, pb.VOL_SLIP_BAR_TICKS), (1, 0, None))
        self.assertEqual(ins.SPECS["MNQ"]["fee_cents"], 50)


class Stress(unittest.TestCase):
    def test_worse_costs_never_help_and_verdict_matches(self):
        bars = {"MNQ": md.synthetic_bars(1200, vol=0.0008, seed=4)}
        r = bt.cost_stress(bars, P)
        self.assertGreaterEqual(r["optimistic"]["total_cents"], r["base"]["total_cents"])
        self.assertGreaterEqual(r["base"]["total_cents"], r["pessimistic"]["total_cents"])
        self.assertEqual(r["survives_pessimistic"], r["pessimistic"]["total_cents"] > 0 and r["pessimistic"]["n_trades"] > 0)
        self.assertEqual((pb.SLIPPAGE_TICKS, pb.STOP_EXTRA_TICKS, pb.VOL_SLIP_BAR_TICKS), (1, 0, None))

    def test_lines_say_when_it_fails(self):
        fake = {n: dict(total_cents=-100, n_trades=5) for n in bt.PROFILES}
        fake["survives_pessimistic"] = False
        text = " ".join(bt.cost_stress_lines(fake))
        self.assertIn("does NOT make money under pessimistic costs", text)
        self.assertIn("placeholder", text)


if __name__ == "__main__":
    unittest.main()
