import unittest
from datetime import datetime, timezone

import expansion
import improvement_notes as notes
import ledger_chain as lc
import prop_accounts as pa
import spend
import setup_paper as sp

NOW = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
T = "2026-11-10T10:00:00Z"
BACKUP = "2026-11-19T08:00:00Z"


class Expansion(unittest.TestCase):
    def setUp(self):
        self.conn = sp.init_db(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.execute("INSERT INTO prop_rule_sets (name, drawdown_type, max_drawdown_cents, daily_loss_cents) "
                          "VALUES ('x-50k','trailing',250000,100000)")
        self.conn.commit()

    def ready_setup(self):
        pa.set_firm_rules(self.conn, "FirmX", rules_source="x", rules_checked_on="2026-11-10",
                          max_accounts=5, max_funded_accounts=2, now=T)
        self.acct = pa.add_prop_account(self.conn, name="x1", firm="FirmX", platform="p", rule_set_name="x-50k",
                                        size_cents=5_000_000, instrument_caps={"MNQ": 5}, now=T)
        self.conn.execute("INSERT INTO strategies (name, created_ts) VALUES ('s', ?)", (T,))
        self.conn.execute("INSERT INTO scorecards (computed_ts, strategy_id, market, n_trades, counts_as_proven) "
                          "VALUES (?,1,'futures',40,1)", (T,))
        self.conn.commit()
        lc.append_entry(self.conn, ts=T, account_id=self.acct, entry_type="payout", amount_cents=-50_000,
                        reasoning="test")
        spend.set_plan(self.conn, 100_000, "2027-06-30", now=T)

    def check(self, **kw):
        kw.setdefault("last_backup_ts", BACKUP)
        return expansion.check(self.conn, "FirmX", now=NOW, **kw)

    def test_empty_ledger_is_not_ready_and_says_why(self):
        r = self.check()
        self.assertFalse(r["ready"])
        text = " ".join(r["blockers"])
        self.assertIn("rules are missing", text)
        self.assertIn("scorecard", text)

    def test_everything_green_is_ready(self):
        self.ready_setup()
        r = self.check()
        self.assertTrue(r["ready"], r["blockers"])

    def test_unproven_strategy_blocks(self):
        self.ready_setup()
        self.conn.execute("INSERT INTO scorecards (computed_ts, strategy_id, market, n_trades, counts_as_proven) "
                          "VALUES (?,1,'futures',40,0)", (T,))   # newer row says not proven
        self.conn.commit()
        self.assertFalse(self.check()["ready"])

    def test_no_payout_blocks_unless_switched_off(self):
        pa.set_firm_rules(self.conn, "FirmX", rules_source="x", rules_checked_on="2026-11-10", now=T)
        self.conn.execute("INSERT INTO strategies (name, created_ts) VALUES ('s', ?)", (T,))
        self.conn.execute("INSERT INTO scorecards (computed_ts, strategy_id, market, n_trades, counts_as_proven) "
                          "VALUES (?,1,'futures',40,1)", (T,))
        self.conn.commit()
        spend.set_plan(self.conn, 100_000, "2027-06-30", now=T)
        self.assertIn("paid out", " ".join(self.check()["blockers"]))
        self.assertTrue(self.check(require_payout=False)["ready"])

    def test_stale_rules_block(self):
        self.ready_setup()
        pa.set_firm_rules(self.conn, "FirmX", rules_source="x", rules_checked_on="2026-09-01",
                          max_accounts=5, max_funded_accounts=2, now=T)
        self.assertFalse(self.check()["ready"])

    def test_account_cap_blocks(self):
        self.ready_setup()
        pa.set_firm_rules(self.conn, "FirmX", rules_source="x", rules_checked_on="2026-11-10",
                          max_accounts=1, max_funded_accounts=2, now=T)
        self.assertIn("cap reached", " ".join(self.check()["blockers"]))

    def test_recent_breach_blocks(self):
        self.ready_setup()
        self.conn.execute("INSERT INTO prop_sim_days (account_id, rule_set_id, day, high_water_cents, floor_cents, "
                          "end_balance_cents, breached, breach_reason) VALUES (?,1,'2026-11-15',1,1,1,1,'daily_loss')",
                          (self.acct,))
        self.conn.commit()
        self.assertIn("breach", " ".join(self.check()["blockers"]))

    def test_open_urgent_note_blocks(self):
        self.ready_setup()
        notes.add_note(self.conn, source="audit", area="code", severity="urgent", title="boom",
                       what_happened="x", now=T)
        self.assertIn("urgent", " ".join(self.check()["blockers"]))

    def test_no_spending_plan_or_over_budget_blocks(self):
        self.ready_setup()
        spend.record_cost(self.conn, 100_001, "evaluation fees", "evaluation", now=T)
        self.assertIn("Budget is used up", " ".join(self.check()["blockers"]))
        c2 = sp.init_db(":memory:")
        self.addCleanup(c2.close)
        self.assertIn("no plan set", " ".join(expansion.check(c2, "FirmX", now=NOW)["blockers"]))

    def test_no_backup_blocks(self):
        self.ready_setup()
        self.assertFalse(self.check(last_backup_ts=None)["ready"])

    def test_run_writes_one_info_note_only_once(self):
        self.ready_setup()
        expansion.run(self.conn, "FirmX", now=NOW, last_backup_ts=BACKUP)
        expansion.run(self.conn, "FirmX", now=NOW, last_backup_ts=BACKUP)
        n = [r for r in notes.list_notes(self.conn, "open") if r["title"] == expansion.TITLE]
        self.assertEqual(len(n), 1)
        self.assertEqual(n[0]["severity"], "info")


if __name__ == "__main__":
    unittest.main()
