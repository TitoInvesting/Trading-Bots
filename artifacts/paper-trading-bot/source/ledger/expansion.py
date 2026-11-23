"""Ready to add another prop account? (2026-11-19)

Plain rules, no model. It reads the ledger and says "ready" or "not yet", with every reason. It never adds an
account, changes a limit or places an order. Passing is NOT proof of an edge: it only means none of the
safety gates we can measure is blocking. The firm's own rules and your own judgment still decide.

Gates (all must pass):
  1. rules       the firm's rules are recorded and were checked in the last 30 days
  2. room        the firm's account caps leave room for one more
  3. proven      at least one strategy passes the scorecard test (30+ trades, t-stat over the bar after variants)
  4. payout      an existing prop account has payouts minus fees above zero (turn off with require_payout=False)
  5. no breach   no prop-sim rule breach in the last 30 days
  6. quiet       no open urgent or attention notes (audit, errors, refusals)
  7. backup      a backup was made in the last 24 hours
  8. budget      a spending plan is set, the budget is not used up and the hard stop date has not passed
"""
from datetime import datetime, timedelta, timezone

import improvement_notes as notes
import prop_accounts as pa
import spend

TITLE = "Ready to add another prop account"


def _ts(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def check(conn, firm, now=None, last_backup_ts=None, require_payout=True):
    now = now or datetime.now(timezone.utc)
    blockers, passed = [], []

    def gate(ok, ok_text, block_text):
        (passed if ok else blockers).append(ok_text if ok else block_text)

    # 1 + 2: the firm's rules and room
    rules = pa.firm_rules(conn, firm)
    stale = pa.rules_are_stale(conn, firm, now=_ts(now))
    gate(not stale, f"{firm} rules recorded and checked within 30 days",
         f"{firm} rules are missing or older than 30 days: re-read the firm's help center and record them")
    if rules is not None:
        total, funded = pa._counts(conn, firm)
        max_total, max_funded = rules[0], rules[1]
        room = (max_total is None or total < max_total)
        gate(room, f"{firm} account cap has room ({total} used)",
             f"{firm} account cap reached ({total} of {max_total})")
        if max_funded is not None:
            gate(funded < max_funded, f"{firm} funded-account cap has room ({funded} used)",
                 f"{firm} funded-account cap reached ({funded} of {max_funded})")

    # 3: a proven strategy (latest scorecard per strategy and market)
    n_proven = conn.execute(
        "SELECT COUNT(*) FROM scorecards WHERE id IN (SELECT MAX(id) FROM scorecards GROUP BY strategy_id, market) "
        "AND counts_as_proven = 1").fetchone()[0]
    gate(n_proven > 0, f"{n_proven} strategy/market pair(s) pass the scorecard test",
         "No strategy passes the scorecard test yet (needs 30+ trades and a t-stat above the bar)")

    # 4: payouts beat fees on an existing prop account
    if require_payout:
        net = conn.execute("SELECT COALESCE(MAX(net_cents), 0) FROM prop_net_result WHERE account_id IN "
                           "(SELECT account_id FROM prop_accounts_current)").fetchone()[0]
        gate(net > 0, "A prop account has paid out more than it cost",
             "No prop account has paid out more than it cost yet (payouts minus fees is not above zero)")

    # 5: no recent breach
    since = _ts(now - timedelta(days=30))[:10]
    breaches = conn.execute("SELECT COUNT(*) FROM prop_sim_days WHERE breached = 1 AND day >= ?", (since,)).fetchone()[0]
    gate(breaches == 0, "No prop-rule breach in the last 30 days",
         f"{breaches} prop-rule breach day(s) in the last 30 days")

    # 6: open notes
    open_bad = [r for r in notes.list_notes(conn, "open") + notes.list_notes(conn, "sent_to_claude")
                if r["severity"] in ("urgent", "attention") and r["title"] != TITLE]
    gate(not open_bad, "No open urgent or attention notes",
         f"{len(open_bad)} open urgent/attention note(s): " + "; ".join(r["title"] for r in open_bad[:3]))

    # 7: backup
    fresh = bool(last_backup_ts) and last_backup_ts >= _ts(now - timedelta(hours=24))
    gate(fresh, "Backup made in the last 24 hours", "No backup in the last 24 hours")

    # 8: spending plan
    sp_ = spend.status(conn, today=now.date())
    gate(sp_["state"] in ("ok", "warning"), "Spending plan set and within budget",
         "Spending: " + (sp_["message"] if sp_["state"] != "no plan" else "no plan set (set a budget and hard stop date)"))

    return dict(ready=not blockers, blockers=blockers, passed=passed)


def run(conn, firm, now=None, last_backup_ts=None, require_payout=True):
    """Check, and write one info note when ready (not repeated while one is open). Returns the result."""
    res = check(conn, firm, now=now, last_backup_ts=last_backup_ts, require_payout=require_payout)
    if res["ready"] and TITLE not in {r["title"] for r in notes.list_notes(conn, "open")}:
        notes.add_note(conn, source="expansion", area="risk", severity="info", title=TITLE,
                       what_happened=f"All gates pass for {firm}: " + "; ".join(res["passed"]) + ".",
                       suggested_change="You decide. Add ONE account, with a different strategy or a genuinely "
                                        "different market, and re-read the firm's rules first.",
                       now=_ts(now) if now else None)
    return res
