"""Tests for scorecards.py (2026-11-16). Run: python3 -m unittest test_scorecards"""
import os
import tempfile
import unittest

import circuit_breaker as cb
import ledger_chain as lc
import paper_broker as pb
import scorecards as sc
import setup_paper as sp

T0 = "2026-11-02T15:00:00Z"


def trade(conn, acct, uid, side, qty, price, stop=None, risk=0, bot="trend-mnq", inst="MNQ", ts=T0):
    r = cb.evaluate(conn, dict(order_uid=uid, account_id=acct, proposed_by=bot, instrument=inst, side=side, quantity=qty,
                               entry_price=price, stop_price=stop, margin_per_unit_cents=100 if stop else 0,
                               risk_cents=risk), now=ts)
    assert r["decision"] == "approved", r
    return pb.execute(conn, r["order_id"], price, ts)


class Stats(unittest.TestCase):
    def test_known_numbers(self):
        s = sc.stats([100, -50, 100, -50])
        self.assertEqual(s["win_rate"], 0.5)
        self.assertEqual(s["avg_win_cents"], 100)
        self.assertEqual(s["avg_loss_cents"], -50)
        self.assertEqual(s["payoff_ratio"], 2.0)
        self.assertEqual(s["profit_factor"], 2.0)
        self.assertEqual(s["expectancy_cents"], 25)
        self.assertEqual(s["max_drawdown_cents"], 50)
        self.assertAlmostEqual(s["t_stat"], 0.5774, places=3)
        self.assertEqual(s["counts_as_proven"], 0)
        self.assertIn("insufficient", s["verdict"])

    def test_required_t_grows_with_variants(self):
        self.assertAlmostEqual(sc.required_t(1), 1.96, places=2)
        self.assertGreater(sc.required_t(10), 2.8)
        self.assertLess(sc.required_t(1), sc.required_t(5))

    def test_proven_needs_sample_and_t_above_threshold(self):
        winners = [120, -30] * 20                             # 40 trades, strongly positive
        self.assertEqual(sc.stats(winners, variants=1)["counts_as_proven"], 1)
        self.assertEqual(sc.stats(winners[:20])["counts_as_proven"], 0)           # only 20 trades
        weak = [10, -9] * 20
        self.assertEqual(sc.stats(weak)["counts_as_proven"], 0)                   # t below the bar
        self.assertEqual(sc.stats(winners, variants=10_000_000)["counts_as_proven"], 0)  # too many variants tried
        self.assertEqual(sc.stats([-5, -6] * 20)["counts_as_proven"], 0)          # negative edge never counts

    def test_empty_and_flat_series_do_not_crash(self):
        self.assertEqual(sc.stats([])["counts_as_proven"], 0)
        self.assertIsNone(sc.stats([5] * 40)["t_stat"])                            # zero spread: no t-stat, no proof
        self.assertEqual(sc.stats([5] * 40)["counts_as_proven"], 0)

    def test_risk_of_ruin_is_reproducible_and_sensible(self):
        pnls = [100, -100] * 20
        a = sc.risk_of_ruin(pnls, 300, seed=5)
        self.assertEqual(a, sc.risk_of_ruin(pnls, 300, seed=5))
        self.assertGreater(a, sc.risk_of_ruin(pnls, 3000, seed=5))
        self.assertIsNone(sc.risk_of_ruin([100], 300))


class Trips(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.conn = sp.init_db(os.path.join(self.dir, "l.db"))
        self.addCleanup(self.conn.close)
        self.acct = sp.create_paper_account(self.conn)
        self.conn.execute("INSERT INTO instructions (ts, kind, payload, issued_by) VALUES (?,?,?,?)",
                          (T0, "resume", "{}", "user"))
        self.conn.commit()

    def test_round_trips_pnl_includes_fees_and_attributes_to_opener(self):
        a = self.acct
        trade(self.conn, a, "o1", "buy", 2, 100.0, stop=90.0, risk=5000)
        trade(self.conn, a, "o2", "sell", 2, 110.0, bot="paper-broker")            # closed by the broker, opened by the bot
        trade(self.conn, a, "o3", "sell", 1, 200.0, stop=210.0, risk=2000)
        trade(self.conn, a, "o4", "buy", 1, 205.0, bot="trend-mnq")
        trade(self.conn, a, "o5", "buy", 1, 300.0, stop=290.0, risk=1000)         # still open: not a trip
        trips = sc.round_trips(self.conn)
        self.assertEqual(len(trips), 2)
        self.assertEqual([t["bot"] for t in trips], ["trend-mnq", "trend-mnq"])
        self.assertEqual(trips[0]["direction"], "long")
        self.assertEqual(trips[0]["pnl_cents"], 10 * 2 * 2 * 100 - 100 - 100)       # 10pt x $2 x 2 lots, minus 2 fills' fees
        self.assertEqual(trips[1]["direction"], "short")
        self.assertEqual(trips[1]["pnl_cents"], -5 * 2 * 100 - 50 - 50)
        self.assertAlmostEqual(trips[0]["r_multiple"], trips[0]["pnl_cents"] / 5000)

    def test_snapshot_appends_and_does_not_blend_or_invent(self):
        a = self.acct
        trade(self.conn, a, "o1", "buy", 1, 100.0, stop=90.0, risk=1000)
        trade(self.conn, a, "o2", "sell", 1, 101.0, bot="trend-mnq")
        first = sc.snapshot(self.conn, now=T0)
        sc.snapshot(self.conn, now="2026-11-03T15:00:00Z")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM scorecards").fetchone()[0], 2)    # appended, not replaced
        self.assertEqual(first[0]["n_trades"], 1)
        self.assertEqual(first[0]["counts_as_proven"], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM strategies").fetchone()[0], 1)   # one row, reused

    def test_variant_family_counts_parent_and_variants(self):
        root = sc.ensure_strategy(self.conn, "trend")
        v1 = sc.ensure_strategy(self.conn, "trend", parent_name="trend", variant_label="ch10")
        sc.ensure_strategy(self.conn, "trend", parent_name="trend", variant_label="ch30")
        sc.ensure_strategy(self.conn, "other")
        self.assertEqual(sc.variants_in_family(self.conn, root), 3)
        self.assertEqual(sc.variants_in_family(self.conn, v1), 3)

    def test_report_lines_are_plain_and_empty_safe(self):
        self.assertEqual(sc.report_lines([]), ["No closed trades yet."])
        trade(self.conn, self.acct, "o1", "buy", 1, 100.0, stop=90.0, risk=1000)
        trade(self.conn, self.acct, "o2", "sell", 1, 101.0, bot="trend-mnq")
        line = sc.report_lines(sc.compute(self.conn))[0]
        self.assertIn("trend-mnq", line)
        self.assertIn("insufficient data", line)


if __name__ == "__main__":
    unittest.main()
