"""Tests for spend.py (2026-11-19). Run: python3 -m unittest test_spend"""
import unittest
from datetime import date

import audit
import ledger_chain as lc
import prop_accounts as pa
import setup_paper as sp
import spend

T = "2026-11-10T10:00:00Z"
TODAY = date(2026, 11, 19)


class Spend(unittest.TestCase):
    def setUp(self):
        self.conn = sp.init_db(":memory:")
        self.addCleanup(self.conn.close)

    def test_no_plan_says_so(self):
        st = spend.status(self.conn, today=TODAY)
        self.assertEqual(st["state"], "no plan")
        self.assertIn("No spending plan", " ".join(spend.lines(st)))

    def test_ok_warning_over_and_past_stop(self):
        spend.set_plan(self.conn, 100_000, "2027-06-30", warn_pct=80, now=T)
        self.assertEqual(spend.status(self.conn, today=TODAY)["state"], "ok")
        spend.record_cost(self.conn, 80_000, "hosting", "hosting", now=T)
        self.assertEqual(spend.status(self.conn, today=TODAY)["state"], "warning")
        spend.record_cost(self.conn, 20_000, "data", "data", now=T)
        st = spend.status(self.conn, today=TODAY)
        self.assertEqual((st["state"], st["left_cents"]), ("over", 0))
        c2 = sp.init_db(":memory:")
        self.addCleanup(c2.close)
        spend.set_plan(c2, 100_000, "2026-11-01", now=T)
        self.assertEqual(spend.status(c2, today=TODAY)["state"], "past stop date")

    def test_latest_plan_wins_and_categories_add_up(self):
        spend.set_plan(self.conn, 100_000, "2027-06-30", now=T)
        spend.set_plan(self.conn, 200_000, "2027-09-30", now=T)
        spend.record_cost(self.conn, 1_000, "replit", "hosting", now=T)
        spend.record_cost(self.conn, 500, "more replit", "hosting", now=T)
        st = spend.status(self.conn, today=TODAY)
        self.assertEqual(st["plan"]["total_budget_cents"], 200_000)
        self.assertEqual(st["by_category"]["hosting"], 1_500)
        self.assertEqual(st["days_to_stop"], (date(2027, 9, 30) - TODAY).days)

    def test_ledger_evaluation_fees_and_payouts_count(self):
        self.conn.execute("INSERT INTO prop_rule_sets (name, drawdown_type, max_drawdown_cents, daily_loss_cents) "
                          "VALUES ('x','trailing',250000,100000)")
        pa.set_firm_rules(self.conn, "F", rules_source="x", rules_checked_on="2026-11-10", now=T)
        acct = pa.add_prop_account(self.conn, name="f1", firm="F", platform="p", rule_set_name="x",
                                   size_cents=5_000_000, instrument_caps={"MNQ": 5}, now=T)
        lc.append_entry(self.conn, ts=T, account_id=acct, entry_type="eval_fee", amount_cents=-13_600, reasoning="eval")
        lc.append_entry(self.conn, ts=T, account_id=acct, entry_type="payout", amount_cents=-50_000, reasoning="payout")
        spend.set_plan(self.conn, 100_000, "2027-06-30", now=T)
        spend.record_cost(self.conn, 2_000, "replit", "hosting", now=T)
        st = spend.status(self.conn, today=TODAY)
        self.assertEqual((st["spent_cents"], st["payouts_cents"], st["net_cents"]), (15_600, 50_000, 34_400))

    def test_bad_inputs_are_refused(self):
        for bad in (-1, 1.5, True):
            with self.assertRaises(ValueError):
                spend.record_cost(self.conn, bad, "x")
        with self.assertRaises(ValueError):
            spend.record_cost(self.conn, 100, "x", "nonsense")
        with self.assertRaises(ValueError):
            spend.record_cost(self.conn, 100, "  ")
        with self.assertRaises(ValueError):
            spend.set_plan(self.conn, 100, "not-a-date")

    def test_audit_flags_over_budget_and_unplanned_spending(self):
        from datetime import datetime, timezone
        now = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
        spend.record_cost(self.conn, 5_000, "replit", "hosting", now=T)
        titles = [f["title"] for f in audit.find_issues(self.conn, now=now, last_backup_ts="2026-11-19T08:00:00Z")]
        self.assertIn("Money has been spent but no spending plan is set", titles)
        spend.set_plan(self.conn, 4_000, "2027-06-30", now=T)
        found = {f["title"]: f for f in audit.find_issues(self.conn, now=now, last_backup_ts="2026-11-19T08:00:00Z")}
        self.assertEqual(found["Spending: over"]["severity"], "urgent")


if __name__ == "__main__":
    unittest.main()
