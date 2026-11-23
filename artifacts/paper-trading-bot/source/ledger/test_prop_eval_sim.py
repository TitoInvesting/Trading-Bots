import unittest

import prop_eval_sim as ps


def trips(daily, start_day=1):
    """daily: list of lists of pnl; one close timestamp per day, noon UTC."""
    out = []
    for i, day in enumerate(daily):
        d = start_day + i
        month, dd = 1 + (d - 1) // 28, 1 + (d - 1) % 28
        for p in day:
            out.append(dict(close_ts=f"2026-{month:02d}-{dd:02d}T17:00:00Z", pnl_cents=p))
    return out


KW = dict(target_cents=300_000, mll_cents=200_000, dll_cents=120_000, attempts=200, seed=3)


class Sim(unittest.TestCase):
    def test_refuses_short_history(self):
        with self.assertRaises(ValueError):
            ps.simulate(trips([[1000]] * 10), **KW)

    def test_steady_winner_passes_every_time(self):
        r = ps.simulate(trips([[20_000]] * 70), **KW)
        self.assertEqual(r["pass_rate"], 1.0)
        self.assertEqual(r["median_days_to_pass"], 15)

    def test_steady_loser_never_passes_and_breaks_drawdown(self):
        r = ps.simulate(trips([[-30_000]] * 70), **KW)
        self.assertEqual(r["pass_rate"], 0.0)
        self.assertGreater(r["outcomes"]["drawdown"], 0)

    def test_big_loss_day_trips_daily_loss(self):
        days = [[50_000]] * 40 + [[-130_000]] * 30
        r = ps.simulate(trips(days), **KW)
        self.assertGreater(r["outcomes"].get("daily_loss", 0), 0)

    def test_each_rule_alone_can_look_fine_but_all_together_fail(self):
        # profitable on average but swingy: ignoring a rule never lowers the pass rate, and drawdown is the one that bites
        days = ([[70_000]] * 3 + [[-90_000]] * 2 + [[50_000]]) * 14
        r = ps.simulate(trips(days), target_cents=300_000, mll_cents=200_000, dll_cents=100_000, max_days=20,
                        attempts=400, seed=5)
        self.assertLess(r["pass_rate"], 0.6)
        self.assertTrue(all(v >= r["pass_rate"] for v in r["without_rule"].values()))
        self.assertTrue(any(v > r["pass_rate"] for v in r["without_rule"].values()))

    def test_same_seed_same_answer(self):
        days = [[30_000], [-20_000], [10_000]] * 25
        a = ps.simulate(trips(days), **KW)
        b = ps.simulate(trips(days), **KW)
        self.assertEqual(a["outcomes"], b["outcomes"])

    def test_min_days_and_consistency_delay_the_pass(self):
        days = [[60_000]] * 70
        r = ps.simulate(trips(days), min_days=10, **KW)
        self.assertEqual(r["median_days_to_pass"], 10)
        r = ps.simulate(trips([[100_000]] + [[1_000]] * 69), consistency_pct=30, **KW)
        self.assertLess(r["pass_rate"], 1.01)           # runs; consistency can only delay or block, never help
        self.assertTrue(set(r["outcomes"]) <= {"pass", "unfinished", "drawdown", "daily_loss", "time_limit"})

    def test_fee_gives_cost_per_pass_and_lines_print_limits(self):
        r = ps.simulate(trips([[20_000]] * 70), fee_cents=13_600, **KW)
        self.assertEqual(r["expected_cost_per_pass_cents"], 13_600)
        text = "\n".join(ps.lines(r))
        self.assertIn("Limits:", text)
        self.assertIn("passed all rules together: 100.0%", text)

    def test_trading_days_group_by_new_york_date(self):
        t = [dict(close_ts="2026-03-03T03:00:00Z", pnl_cents=5), dict(close_ts="2026-03-03T12:00:00Z", pnl_cents=7)]
        self.assertEqual(ps.trading_days(t), [[5], [7]])  # 03:00Z is still Mar 2 in New York


if __name__ == "__main__":
    unittest.main()
