"""Tests for the holdout (2026-11-19). Run: python3 -m unittest test_holdout"""
import unittest

import backtest as bt
import market_data as md
import setup_paper as sp

P = dict(channel=10, exit_channel=5, atr_n=5, atr_mult=2.0)


def bars():
    return {"MNQ": md.synthetic_bars(1500, vol=0.0008, seed=4)}


class Holdout(unittest.TestCase):
    def setUp(self):
        self.conn = sp.init_db(":memory:")
        self.addCleanup(self.conn.close)

    def test_split_keeps_holdout_out_of_development_data(self):
        b = bars()
        dev, cut = bt.split_holdout(b, 0.2)
        self.assertEqual(cut, 1200)
        self.assertEqual(len(dev["MNQ"]), 1200)
        self.assertEqual(dev["MNQ"][-1]["ts"], b["MNQ"][1199]["ts"])

    def test_first_look_runs_and_is_logged(self):
        r = bt.holdout_test(self.conn, bars(), P, "trend-a")
        self.assertEqual(r["prior_looks"], 0)
        row = self.conn.execute("SELECT actor, kind FROM log_events WHERE actor = 'holdout'").fetchall()
        self.assertEqual(row, [("holdout", "note")])
        self.assertIn("Holdout test", " ".join(bt.holdout_lines(r, "trend-a")))

    def test_second_look_same_name_is_refused(self):
        bt.holdout_test(self.conn, bars(), P, "trend-a")
        with self.assertRaises(bt.HoldoutAlreadyUsed):
            bt.holdout_test(self.conn, bars(), P, "trend-a")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM log_events WHERE actor = 'holdout'").fetchone()[0], 1)

    def test_each_extra_look_raises_the_bar(self):
        a = bt.holdout_test(self.conn, bars(), P, "trend-a")
        b = bt.holdout_test(self.conn, bars(), P, "trend-b")
        self.assertEqual(b["prior_looks"], 1)
        self.assertGreater(b["stats"]["required_t"], a["stats"]["required_t"])

    def test_new_data_is_a_fresh_holdout(self):
        bt.holdout_test(self.conn, bars(), P, "trend-a")
        more = {"MNQ": md.synthetic_bars(1600, vol=0.0008, seed=4)}
        r = bt.holdout_test(self.conn, more, P, "trend-a")
        self.assertEqual(r["prior_looks"], 0)

    def test_passed_needs_pessimistic_costs_positive(self):
        r = bt.holdout_test(self.conn, bars(), P, "trend-a")
        self.assertEqual(r["passed"], bool(r["stats"]["counts_as_proven"]) and r["pessimistic_total_cents"] > 0)


if __name__ == "__main__":
    unittest.main()
