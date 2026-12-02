"""The "This week's trades" quick view (added 2026-11-13).

A read-only window onto the ledger: what the bots traded each day for the last 7 days, newest day first.
The window moves forward by itself every day. NOTHING IS DELETED: the orders, fills and entries tables
keep the full history forever; this only chooses which part to show.

Days follow your own clock (default America/Los_Angeles), not UTC, so a trade at 9pm Pacific shows on the
day you remember it.
"""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

UTC_FMT = "%Y-%m-%dT%H:%M:%SZ"

QUERY = """
SELECT MIN(f.ts)                                   AS first_fill_ts,
       o.id                                        AS order_id,
       a.name                                      AS account,
       a.market                                    AS market,
       a.mode                                      AS mode,
       o.instrument                                AS instrument,
       o.side                                      AS side,
       SUM(f.quantity)                             AS quantity,
       SUM(f.quantity * f.price) / SUM(f.quantity) AS avg_price,
       o.proposed_by                               AS proposed_by,
       o.reasoning                                 AS reasoning,
       COALESCE((SELECT SUM(e.amount_cents) FROM entries e
                  WHERE e.order_id = o.id
                    AND e.entry_type IN ('realized_pnl','fee','funding')), 0) AS result_cents
FROM fills f
JOIN orders o   ON o.id = f.order_id
JOIN accounts a ON a.id = o.account_id
WHERE f.ts >= ? {mode_filter}
GROUP BY o.id, a.id
ORDER BY first_fill_ts
"""


def week_window(now=None, tz="America/Los_Angeles"):
    """Return (start_utc, zone, first_local_date, last_local_date) for the last 7 calendar days."""
    zone = ZoneInfo(tz)
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(zone).date()
    first = today - timedelta(days=6)
    start_utc = datetime.combine(first, time.min, tzinfo=zone).astimezone(timezone.utc)
    return start_utc, zone, first, today


def weekly_trades(conn, now=None, tz="America/Los_Angeles", mode=None):
    """What the bots traded in the last 7 days, grouped by day (newest first).

    mode: 'paper', 'live' or 'prop_sim' to show one kind only (paper and live never mix on one screen).
    Returns {"from", "to", "total_cents", "days": [{"date", "result_cents", "trades": [...]}]}.
    Every one of the 7 days is listed, with an empty trades list on days with no trading.
    """
    start_utc, zone, first, today = week_window(now, tz)
    args = [start_utc.strftime(UTC_FMT)]
    mode_filter = ""
    if mode:
        mode_filter = "AND a.mode = ?"
        args.append(mode)
    days = {first + timedelta(days=i): [] for i in range(7)}
    for row in conn.execute(QUERY.format(mode_filter=mode_filter), args):
        (ts, order_id, account, market, row_mode, instrument, side, qty, price,
         proposed_by, reasoning, result) = row
        local = datetime.strptime(ts, UTC_FMT).replace(tzinfo=timezone.utc).astimezone(zone)
        if local.date() in days:
            days[local.date()].append({
                "time": local.strftime("%I:%M %p").lstrip("0"), "order_id": order_id,
                "account": account, "market": market, "mode": row_mode, "instrument": instrument,
                "side": side, "quantity": qty, "avg_price": price, "result_cents": result,
                "proposed_by": proposed_by, "reasoning": reasoning})
    out = []
    for d in sorted(days, reverse=True):
        total = sum(t["result_cents"] for t in days[d])
        out.append({"date": d.isoformat(), "result_cents": total, "trades": days[d]})
    return {"from": first.isoformat(), "to": today.isoformat(),
            "total_cents": sum(d["result_cents"] for d in out), "days": out}
