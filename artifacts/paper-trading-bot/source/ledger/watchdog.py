"""Open-loss watchdog (lesson from the old app, 2026-11-13).

The old app only checked its daily loss limit when a NEW order was placed, and only counted
closed losses, so a $500 limit was overshot by $6,269. This watchdog is meant to run every
minute from the bots' service. It is given the account's current open profit/loss (from the
latest prices, in cents; negative = losing) and, if realized + fees + open loss crosses the
daily-loss limit or the drawdown limit, it writes a pause for that account. Closing orders are
never blocked by a pause, so the bots can still get out.
"""
import json
from datetime import datetime, timezone

import circuit_breaker as cb
import lucid_rules as lr


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check_open_loss(conn, account_id, open_pnl_cents, now=None):
    """Returns {"breached": bool, "reason": str|None, "paused_now": bool}."""
    now = now or _now()
    lim = cb._limits(conn, account_id)
    if lim is None:
        return {"breached": False, "reason": "no_limits", "paused_now": False}
    _, daily_pct, dd_pct, _, _ = lim
    day = now[:10]
    start = conn.execute("SELECT COALESCE(SUM(amount_cents), 0) FROM entries WHERE account_id = ? AND ts < ?",
                         (account_id, day)).fetchone()[0]
    today = conn.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) FROM entries WHERE account_id = ? AND ts >= ? "
        "AND entry_type IN ('realized_pnl','fee','funding')", (account_id, day)).fetchone()[0]
    today += min(open_pnl_cents, 0)          # only open LOSSES make the check stricter
    reason = None
    if start > 0 and today < 0 and -today * 100 >= daily_pct * start:
        reason = "daily_loss_limit_with_open_positions"
    else:
        running = peak = 0
        for (amount,) in conn.execute(
                "SELECT amount_cents FROM entries WHERE account_id = ? "
                "AND entry_type NOT IN ('withdrawal','transfer_out','payout') ORDER BY id", (account_id,)):
            running += amount
            peak = max(peak, running)
        running += min(open_pnl_cents, 0)
        if peak > 0 and (peak - running) * 100 >= dd_pct * peak:
            reason = "max_drawdown_with_open_positions"
    if reason is None:
        return {"breached": False, "reason": None, "paused_now": False}
    already = cb._latest_instruction(conn, account_id, ("pause", "resume")) == "pause"
    if not already:
        conn.execute("INSERT INTO instructions (ts, account_id, kind, payload, issued_by) VALUES (?,?,?,?,?)",
                     (now, account_id, "pause", json.dumps({"reason": reason, "open_pnl_cents": open_pnl_cents}),
                      "watchdog"))
        conn.execute("INSERT INTO log_events (ts, account_id, actor, kind, reasoning, detail) "
                     "VALUES (?,?,?,?,?,?)",
                     (now, account_id, "watchdog", "decision", "Paused account: " + reason,
                      json.dumps({"open_pnl_cents": open_pnl_cents})))
        conn.commit()
    return {"breached": True, "reason": reason, "paused_now": not already}


def check_lucid(conn, account_id, open_pnl_cents, now=None):
    """Lucid futures accounts only. Run every few seconds while a position is open, every minute otherwise.
    Records an equity sample (the trailing line follows it), then reports:
      flatten_now  the bots must close everything (cushion reached, daily loss reached, or a news window)
      paused_now   a watchdog pause was written (only for the max-loss cushion; resume is manual)
    The daily-loss stop and the news window need no pause: the breaker refuses new risk by itself and
    both clear on their own (next session, or when the news is over)."""
    now = now or _now()
    r = lr.rules(conn, account_id)
    if r is None:
        return {"applies": False, "flatten_now": False, "paused_now": False, "reasons": []}
    lr.record_mark(conn, account_id, open_pnl_cents, now)
    st = lr.equity_state(conn, account_id, r, open_pnl_cents)
    dl = lr.dll_state(conn, account_id, r, open_pnl_cents, now)
    nw = lr.news_state(conn, account_id, now)
    hr = lr.hours_state(conn, account_id, now)
    reasons = []
    if st["hard_breach"]:
        reasons.append("max_loss_limit_reached")
    elif st["stop"]:
        reasons.append("max_loss_cushion_reached")
    if dl["stop"]:
        reasons.append("daily_loss_limit")
    if nw["required"] and nw["stale"]:
        reasons.append("news_calendar_stale")
    elif nw["must_be_flat"]:
        reasons.append("news_flat_window")
    if hr["must_flatten"]:
        reasons.append("session_close")
    paused_now = False
    if st["stop"]:
        already = cb._latest_instruction(conn, account_id, ("pause", "resume")) == "pause"
        if not already:
            conn.execute("INSERT INTO instructions (ts, account_id, kind, payload, issued_by) VALUES (?,?,?,?,?)",
                         (now, account_id, "pause", json.dumps({"reason": reasons[0], "equity_cents": st["equity"]}),
                          "watchdog"))
            conn.execute("INSERT INTO log_events (ts, account_id, actor, kind, reasoning, detail) VALUES (?,?,?,?,?,?)",
                         (now, account_id, "watchdog", "decision", "Paused Lucid account: " + reasons[0],
                          json.dumps({"equity_cents": st["equity"], "stop_level_cents": st["stop_level"],
                                      "lucid_line_cents": st["level"]})))
            conn.commit()
            paused_now = True
    return {"applies": True, "flatten_now": bool(reasons), "paused_now": paused_now, "reasons": reasons,
            "equity_cents": st["equity"], "peak_cents": st["peak"], "lucid_line_cents": st["level"],
            "bot_stop_level_cents": st["stop_level"], "locked": st["locked"],
            "daily_loss_cents": dl["loss"], "news_event": nw["event"], "seconds_to_close": hr["seconds_to_close"]}
