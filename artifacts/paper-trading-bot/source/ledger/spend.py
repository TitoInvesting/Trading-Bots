"""Spending tracker (2026-11-19): what the project has cost, against the budget and stop date YOU set.

Evaluation fees come from the ledger itself ('eval_fee' entries on prop accounts, payouts too). Every other cost
(hosting, data, model API, tools, resets you paid outside the ledger) is logged by hand with record_cost.
The plan (budget, hard stop date, warning percent) is a log_events row; the latest one counts.
Nothing here moves money or changes a limit: it reports, warns, and feeds the 'ready to add an account' check.
"""
import json
from datetime import date, datetime, timezone

import ledger_chain as lc

CATEGORIES = ("evaluation", "reset", "data", "hosting", "api", "tools", "other")
ACTOR = "spend"


def _cents(v, name):
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        raise ValueError(f"{name} must be a whole number of cents, 0 or more")
    return v


def set_plan(conn, total_budget_cents, hard_stop_date, warn_pct=80, now=None):
    _cents(total_budget_cents, "total_budget_cents")
    datetime.strptime(hard_stop_date, "%Y-%m-%d")
    if not 1 <= warn_pct <= 100:
        raise ValueError("warn_pct must be between 1 and 100")
    plan = dict(total_budget_cents=total_budget_cents, hard_stop_date=hard_stop_date, warn_pct=warn_pct)
    conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning, detail) VALUES (?,?,?,?,?)",
                 (now or lc.utc_now(), ACTOR, "config_change", "spend plan set", json.dumps({"spend_plan": plan})))
    conn.commit()
    return plan


def record_cost(conn, cents, what, category="other", now=None):
    _cents(cents, "cents")
    if category not in CATEGORIES:
        raise ValueError(f"category must be one of {CATEGORIES}")
    if not what or not what.strip():
        raise ValueError("say what the cost was for")
    conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning, detail) VALUES (?,?,?,?,?)",
                 (now or lc.utc_now(), ACTOR, "config_change", f"cost: {what.strip()[:120]}",
                  json.dumps({"spend_cost": dict(cents=cents, category=category, what=what.strip()[:120])})))
    conn.commit()


def status(conn, today=None):
    today = today or datetime.now(timezone.utc).date()
    plan, logged, by_cat = None, 0, {}
    for (detail,) in conn.execute("SELECT detail FROM log_events WHERE actor = ? ORDER BY id", (ACTOR,)):
        d = json.loads(detail or "{}")
        if "spend_plan" in d:
            plan = d["spend_plan"]
        elif "spend_cost" in d:
            c = d["spend_cost"]
            logged += c["cents"]
            by_cat[c["category"]] = by_cat.get(c["category"], 0) + c["cents"]
    fees, payouts = conn.execute("SELECT COALESCE(-SUM(fees_cents),0), COALESCE(SUM(payouts_cents),0) FROM prop_net_result").fetchone()
    if fees:
        by_cat["evaluation (ledger)"] = fees
    spent = logged + fees
    out = dict(plan=plan, spent_cents=spent, by_category=by_cat, payouts_cents=payouts, net_cents=payouts - spent)
    if plan is None:
        return dict(out, state="no plan", left_cents=None, pct_used=None, days_to_stop=None,
                    message="No spending plan set yet: set a total budget and a hard stop date.")
    left = plan["total_budget_cents"] - spent
    pct = (spent / plan["total_budget_cents"] * 100) if plan["total_budget_cents"] else (100.0 if spent else 0.0)
    days = (date.fromisoformat(plan["hard_stop_date"]) - today).days
    if left <= 0:
        state, msg = "over", "Budget is used up: no new evaluation fees. Review the plan before spending more."
    elif days < 0:
        state, msg = "past stop date", "The hard stop date has passed: if no strategy is proven, stop and review the whole plan."
    elif pct >= plan["warn_pct"]:
        state, msg = "warning", f"{pct:.0f}% of the budget is spent."
    else:
        state, msg = "ok", f"{pct:.0f}% of the budget is spent."
    return dict(out, state=state, left_cents=left, pct_used=pct, days_to_stop=days, message=msg)


def lines(st):
    d = lambda c: f"${c / 100:,.2f}"
    if st["plan"] is None:
        return [st["message"]]
    out = [f"Budget {d(st['plan']['total_budget_cents'])}, spent {d(st['spent_cents'])}, left {d(st['left_cents'])} "
           f"({st['state'].upper()}). Hard stop date {st['plan']['hard_stop_date']} ({st['days_to_stop']} days).",
           f"Payouts {d(st['payouts_cents'])}; payouts minus all costs {d(st['net_cents'])}."]
    for cat, c in sorted(st["by_category"].items()):
        out.append(f"  {cat}: {d(c)}")
    out.append(st["message"])
    return out
