"""Money made (2026-11-21): what the bots made or lost, by period and by instrument. Display only.

Counts trading results only: realized profit and loss, trading fees and funding. Deposits, withdrawals, payouts, evaluation
fees and prop-firm capital are NOT in these numbers, so they never make a result look bigger or smaller (that is the 'prop
profit' view, kept apart on purpose). Open (unrealized) profit and loss is shown elsewhere and is not counted here.
Days follow your own clock (default America/Los_Angeles). Paper and live results are never added together:
the caller passes the account ids of one kind at a time.
Periods: today, last 7 days (today and the 6 days before), this calendar month so far, all time.
Nothing here writes to the ledger or changes a limit.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import scorecards as sc

FMT = "%Y-%m-%dT%H:%M:%SZ"
TYPES = ("realized_pnl", "fee", "funding")
PERIODS = ("today", "week", "month", "all")


def _starts(now, tz):
    local = now.astimezone(ZoneInfo(tz))
    day0 = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return dict(today=day0, week=day0 - timedelta(days=6), month=day0.replace(day=1), all=None)


def summary(conn, account_ids, now=None, tz="America/Los_Angeles"):
    """dict(totals={period: cents}, by_instrument=[{instrument, today, week, month, all, trades, wins}],
    best=instrument|None, worst=instrument|None). best/worst are by all-time result and only named when at least two
    instruments traded and they differ."""
    now = now or datetime.now(timezone.utc)
    starts = _starts(now, tz)
    totals = {p: 0 for p in PERIODS}
    inst = {}
    ids = list(account_ids)
    if not ids:
        return dict(totals=totals, by_instrument=[], best=None, worst=None)
    q = ",".join("?" * len(ids))
    rows = conn.execute(
        f"SELECT e.ts, e.amount_cents, COALESCE(o.instrument, e.asset, 'other') FROM entries e "
        f"LEFT JOIN orders o ON o.id = e.order_id WHERE e.account_id IN ({q}) AND e.entry_type IN ({','.join('?' * len(TYPES))})",
        ids + list(TYPES)).fetchall()
    for ts, amount, name in rows:
        when = datetime.strptime(ts, FMT).replace(tzinfo=timezone.utc)
        row = inst.setdefault(name, dict(instrument=name, trades=0, wins=0, **{p: 0 for p in PERIODS}))
        for p in PERIODS:
            if starts[p] is None or when >= starts[p]:
                totals[p] += amount
                row[p] += amount
    for aid in ids:
        for t in sc.round_trips(conn, aid):
            row = inst.setdefault(t["instrument"], dict(instrument=t["instrument"], trades=0, wins=0, **{p: 0 for p in PERIODS}))
            row["trades"] += 1
            row["wins"] += 1 if t["pnl_cents"] > 0 else 0
    ordered = sorted(inst.values(), key=lambda r: -r["all"])
    best = worst = None
    if len(ordered) >= 2 and ordered[0]["all"] != ordered[-1]["all"]:
        best, worst = ordered[0]["instrument"], ordered[-1]["instrument"]
    return dict(totals=totals, by_instrument=ordered, best=best, worst=worst)
