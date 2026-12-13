"""Evaluation pass simulator (2026-11-21): would this strategy pass a prop evaluation, with ALL the rules at once?

Why: a published test found a strategy that passed each rule alone (daily loss, total drawdown, profit target,
time limit...) but passed all of them together 0 times in 1,000 tries. Checking rules one at a time hides that.

How: take a strategy's past trades (backtest or paper), group them into trading days (New York date of the close),
then build many fake evaluation attempts by drawing whole days at random (in blocks, so losing streaks keep
their shape) and applying the firm's rules in order trade by trade. Seeded, so the same inputs give the same answer.

Honest limits (printed with every result):
 - It assumes future days look like past days. A short history gives a wide, unreliable answer: it refuses under MIN_DAYS.
 - Only realized trade results are checked, not open profit or loss inside a trade, so intraday breaches are
   undercounted and the pass rate is optimistic.
 - Rule values come from the rule set YOU copied from the firm. Defaults below are placeholders for tests only.
Nothing here places an order, changes a limit or touches the ledger.
"""
import random
from datetime import datetime
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
MIN_DAYS = 60
RULES = ("daily_loss", "drawdown", "time_limit", "consistency")


def trading_days(trips):
    """[[pnl_cents, ...], ...] one list per New York calendar day of the close, oldest first."""
    by = {}
    for t in sorted(trips, key=lambda t: t["close_ts"]):
        d = datetime.strptime(t["close_ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=ZoneInfo("UTC")).astimezone(NY).date()
        by.setdefault(d, []).append(t["pnl_cents"])
    return [by[d] for d in sorted(by)]


def attempt(days, rng, *, target_cents, mll_cents, dll_cents=None, lock_cents=10_000, min_days=0, max_days=None,
            consistency_pct=None, drawdown_type="intraday", block=5, hard_cap_days=400, off=()):
    """One fake evaluation. Returns ('pass'|'daily_loss'|'drawdown'|'time_limit'|'consistency'|'unfinished', trading_days_used).
    `off` lists rules to ignore (used to see which rule costs the most)."""
    bal, hw, floor_locked = 0, 0, False
    day_totals, n = [], 0
    limit = min(max_days or hard_cap_days, hard_cap_days)
    pos = 0
    sampled = []
    while n < limit:
        if pos >= len(sampled):                       # draw the next block of consecutive days
            start = rng.randrange(0, max(1, len(days) - block + 1))
            sampled, pos = days[start:start + block], 0
        trades = sampled[pos]
        pos += 1
        n += 1
        day_pnl = 0
        floor = lock_cents if floor_locked else (hw - mll_cents)
        for p in trades:
            bal += p
            day_pnl += p
            if drawdown_type != "eod":
                hw = max(hw, bal)
                floor = hw - mll_cents
                if floor >= lock_cents:
                    floor_locked = True
                if floor_locked:
                    floor = lock_cents
            if dll_cents is not None and "daily_loss" not in off and day_pnl <= -dll_cents:
                return "daily_loss", n
            if "drawdown" not in off and bal <= floor:
                return "drawdown", n
        if drawdown_type == "eod":
            hw = max(hw, bal)
            if hw - mll_cents >= lock_cents:
                floor_locked = True
        day_totals.append(day_pnl)
        if bal >= target_cents and n >= min_days:
            if consistency_pct and "consistency" not in off:
                best = max(day_totals)
                if bal > 0 and best > bal * consistency_pct / 100.0:
                    continue                         # keep trading: the best day is too large a share of the profit
            return "pass", n
    if max_days is not None and "time_limit" not in off and n >= max_days:
        return "time_limit", n
    return "unfinished", n


def simulate(trips, *, target_cents, mll_cents, dll_cents=None, lock_cents=10_000, min_days=0, max_days=None,
             consistency_pct=None, drawdown_type="intraday", attempts=1000, seed=1, block=5, fee_cents=None):
    days = trading_days(trips)
    if len(days) < MIN_DAYS:
        raise ValueError(f"only {len(days)} trading days of history; need at least {MIN_DAYS} for a meaningful answer")
    kw = dict(target_cents=target_cents, mll_cents=mll_cents, dll_cents=dll_cents, lock_cents=lock_cents,
              min_days=min_days, max_days=max_days, consistency_pct=consistency_pct,
              drawdown_type=drawdown_type, block=block)

    def run(off=()):
        rng = random.Random(seed)
        out = {}
        used = []
        for _ in range(attempts):
            r, n = attempt(days, rng, off=off, **kw)
            out[r] = out.get(r, 0) + 1
            if r == "pass":
                used.append(n)
        used.sort()
        return out, used

    res, used = run()
    pass_rate = res.get("pass", 0) / attempts
    result = dict(history_days=len(days), attempts=attempts, seed=seed, outcomes=res, pass_rate=pass_rate,
                  median_days_to_pass=used[len(used) // 2] if used else None, params=dict(kw), without_rule={})
    active = [r for r, on in (("daily_loss", dll_cents is not None), ("drawdown", True),
                              ("time_limit", max_days is not None), ("consistency", bool(consistency_pct))) if on]
    for rule in active:
        o, _ = run(off=(rule,))
        result["without_rule"][rule] = o.get("pass", 0) / attempts
    if fee_cents is not None:
        result["fee_cents"] = fee_cents
        result["expected_cost_per_pass_cents"] = int(round(fee_cents / pass_rate)) if pass_rate > 0 else None
    pos_pnl = sum(t["pnl_cents"] for t in trips if t.get("pnl_cents", 0) > 0)
    micro_pnl = 0
    for t in trips:
        if t.get("open_ts") and t.get("close_ts") and t.get("pnl_cents", 0) > 0:
            try:
                t0 = datetime.strptime(t["open_ts"], "%Y-%m-%dT%H:%M:%SZ")
                t1 = datetime.strptime(t["close_ts"], "%Y-%m-%dT%H:%M:%SZ")
                if (t1 - t0).total_seconds() <= 5.0:
                    micro_pnl += t["pnl_cents"]
            except Exception:
                pass
    share = (micro_pnl / pos_pnl) if pos_pnl > 0 else 0.0
    result["microscalp_profit_share"] = share
    result["microscalp_warning"] = share > 0.5
    return result


def lines(r):
    pct = lambda x: f"{100 * x:.1f}%"
    o = r["outcomes"]
    out = [f"Evaluation simulation: {r['attempts']} fake attempts drawn from {r['history_days']} trading days (seed {r['seed']})",
           f"  passed all rules together: {pct(r['pass_rate'])}"
           + (f"  (median {r['median_days_to_pass']} trading days)" if r["median_days_to_pass"] else "")]
    for k in ("daily_loss", "drawdown", "time_limit", "consistency", "unfinished"):
        if o.get(k):
            out.append(f"  ended by {k.replace('_', ' ')}: {pct(o[k] / r['attempts'])}")
    if r["without_rule"]:
        out.append("  pass rate if one rule were ignored (shows which rule costs the most):")
        for k, v in r["without_rule"].items():
            out.append(f"    without {k.replace('_', ' ')}: {pct(v)}")
    if "expected_cost_per_pass_cents" in r:
        c = r["expected_cost_per_pass_cents"]
        out.append("  expected evaluation fees per pass: " + (f"${c / 100:,.0f}" if c is not None else "no passes, no estimate"))
    out.append("  Limits: assumes future days look like past days; checks closed trades only (intraday dips are missed), "
               "so the real pass rate is likely lower. Rule values must come from the firm's own page.")
    return out
