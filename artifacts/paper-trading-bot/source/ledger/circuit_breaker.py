"""Circuit breaker for the trading bot ledger (design draft, 2026-11-08).

A bot asks for an order; evaluate() runs the checks below in order, stops at the first
failure, and records the decision in the `orders` table (approved or refused, with the
checks it ran). Only a result whose decision is "approved" may reach a broker adapter.
Any exception raised by evaluate() itself must be treated as a refusal.

The model never sees or changes these limits. They live in the database (limits,
instrument_limits, instructions) and are only changed by rows you create.

Checks, in order:
  0 request           well-formed order, known account
  1 pause             latest pause/resume for the whole system and for the account
  2 live_go_ahead     live accounts need your go_ahead instruction
  3 idempotency       an order_uid that was seen before is refused, no second order
  4 event_blackout    Lucid accounts on LucidDaily: no new risk near USD red-folder news; stub elsewhere
  5 instrument_cap    resulting position must not exceed the hard cap for that instrument
  6 remaining_budget  extra margin must fit in the remaining budget
  7 loss_limits       daily loss, max drawdown, and prop-sim breaches
  8 risk_per_trade    leverage, stop-loss, and risk as a percent of balance
  9 prop_cross_account  several accounts at one prop firm: no hedging across accounts (Lucid: correlated
                        groups count), one margin cap
 10 lucid_loss          Lucid accounts: intraday trailing max loss + daily loss, with a safety buffer
 11 lucid_size_hours    Lucid accounts: no new risk near/after the close; minis and micros count together

Orders that only reduce or close a position skip checks 6 to 9, so a limit breach can
never stop you from getting out. Pause (check 1) still blocks them; whether a pause
should allow exits is an open decision.

Assumptions to confirm: a daily-loss breach in prop_sim_days blocks the rest of that
day, and a max-drawdown breach ends the simulated account. Real firms may differ, so
copy each firm's rules into prop_rule_sets from its own help center.
"""
import json
import math
from datetime import datetime, timezone

import lucid_rules as lr

EPS = 1e-9

ORDER_COLUMNS = ("strategy_id", "market_condition", "proposed_by", "instrument", "side",
                 "quantity", "entry_price", "stop_price", "leverage",
                 "margin_per_unit_cents", "risk_cents", "reasoning")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _latest_instruction(conn, scope, kinds):
    marks = ",".join("?" * len(kinds))
    row = conn.execute(
        f"SELECT kind FROM instructions WHERE account_id IS ? AND kind IN ({marks}) "
        "ORDER BY id DESC LIMIT 1", (scope, *kinds)).fetchone()
    return row[0] if row else None


def _limits(conn, account_id):
    return conn.execute(
        "SELECT risk_per_trade_pct, daily_loss_pct, max_drawdown_pct, max_leverage, require_stop "
        "FROM limits WHERE account_id = ? ORDER BY id DESC LIMIT 1", (account_id,)).fetchone()


def _balance(conn, account_id):
    return conn.execute("SELECT COALESCE(SUM(amount_cents), 0) FROM entries WHERE account_id = ?",
                        (account_id,)).fetchone()[0]


# ---- the checks: each returns (ok, reason) -------------------------------------------

def _c_request(conn, p, ctx):
    acct = conn.execute("SELECT mode FROM accounts WHERE id = ?", (p["account_id"],)).fetchone()
    if acct is None:
        return False, "unknown_account"
    if p["side"] not in ("buy", "sell"):
        return False, "bad_side"
    q = p["quantity"]
    if isinstance(q, bool) or not isinstance(q, (int, float)) or not math.isfinite(q) or q <= 0:
        return False, "bad_quantity"
    if not isinstance(p["instrument"], str) or not p["instrument"]:
        return False, "bad_instrument"
    row = conn.execute("SELECT net_quantity FROM open_positions WHERE account_id = ? AND instrument = ?",
                       (p["account_id"], p["instrument"])).fetchone()
    net = row[0] if row else 0.0
    new_net = net + (q if p["side"] == "buy" else -q)
    ctx.update(mode=acct[0], net=net, resulting=abs(new_net),
               adds=abs(new_net) > abs(net) + EPS,
               extra=max(abs(new_net) - abs(net), 0.0))
    return True, None


SYSTEM_PAUSERS = ("watchdog", "runner")      # automatic pauses (loss watchdog, restart guard) never trap exits


def _latest_pause_by_watchdog(conn, scope):
    row = conn.execute(
        "SELECT kind, issued_by FROM instructions WHERE account_id IS ? AND kind IN ('pause','resume') "
        "ORDER BY id DESC LIMIT 1", (scope,)).fetchone()
    return bool(row) and row[0] == "pause" and row[1] in SYSTEM_PAUSERS


def _c_pause(conn, p, ctx):
    for scope, reason in ((None, "paused_system"), (p["account_id"], "paused_account")):
        if _latest_instruction(conn, scope, ("pause", "resume")) == "pause":
            # A pause written by the loss watchdog stops new risk but never traps an open position.
            # (A pause the user presses by hand still blocks everything: spec decision still open.)
            if not ctx.get("adds", True) and _latest_pause_by_watchdog(conn, scope):
                continue
            return False, reason
    return True, None


def _c_go_ahead(conn, p, ctx):
    if ctx["mode"] != "live":
        return True, None
    if _latest_instruction(conn, p["account_id"], ("go_ahead", "revoke_go_ahead")) == "go_ahead":
        return True, None
    return False, "live_without_go_ahead"


def _c_idempotency(conn, p, ctx):
    seen = conn.execute("SELECT 1 FROM orders WHERE order_uid = ?", (p["order_uid"],)).fetchone()
    ctx["duplicate"] = bool(seen)
    return (False, "duplicate_order_uid") if seen else (True, None)


def _c_blackout(conn, p, ctx):
    """Real for Lucid accounts that need news flatness (LucidDaily); a stub for everything else."""
    n = lr.news_state(conn, p["account_id"], ctx["now"])
    if not n["required"]:
        return True, "not_built_yet"
    if not ctx["adds"]:
        return True, "reducing_order"            # getting out is never blocked
    if n["stale"]:
        return False, "news_calendar_stale"
    if n["block_new"]:
        return False, "news_blackout"
    return True, "news_clear"


def _c_instrument_cap(conn, p, ctx):
    row = conn.execute(
        "SELECT max_contracts FROM instrument_limits WHERE account_id = ? AND instrument = ? "
        "ORDER BY id DESC LIMIT 1", (p["account_id"], p["instrument"])).fetchone()
    if row is None:
        return False, "no_instrument_cap"
    if ctx["adds"] and ctx["resulting"] > row[0] + EPS:
        return False, "over_instrument_cap"
    return True, None


def _c_budget(conn, p, ctx):
    if not ctx["adds"]:
        return True, "reducing_order"
    mpu = p.get("margin_per_unit_cents")
    if isinstance(mpu, bool) or not isinstance(mpu, (int, float)) or mpu < 0:
        return False, "missing_margin"
    required = int(math.ceil(ctx["extra"] * mpu - EPS))
    row = conn.execute("SELECT remaining_cents FROM remaining_budget WHERE account_id = ?",
                       (p["account_id"],)).fetchone()
    if row is None or row[0] is None:
        return False, "no_budget_cap"
    if required > row[0]:
        return False, "over_remaining_budget"
    return True, None


def _c_loss_limits(conn, p, ctx):
    if not ctx["adds"]:
        return True, "reducing_order"
    lim = _limits(conn, p["account_id"])
    if lim is None:
        return False, "no_limits"
    _, daily_pct, dd_pct, _, _ = lim
    day = ctx["now"][:10]
    start = conn.execute("SELECT COALESCE(SUM(amount_cents), 0) FROM entries WHERE account_id = ? AND ts < ?",
                         (p["account_id"], day)).fetchone()[0]
    today = conn.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) FROM entries WHERE account_id = ? AND ts >= ? "
        "AND entry_type IN ('realized_pnl','fee','funding')", (p["account_id"], day)).fetchone()[0]
    if start > 0 and today < 0 and -today * 100 >= daily_pct * start:
        return False, "daily_loss_limit"
    running = peak = 0
    for (amount,) in conn.execute(
            "SELECT amount_cents FROM entries WHERE account_id = ? "
            "AND entry_type NOT IN ('withdrawal','transfer_out','payout') ORDER BY id", (p["account_id"],)):
        running += amount
        peak = max(peak, running)
    if peak > 0 and (peak - running) * 100 >= dd_pct * peak:
        return False, "max_drawdown"
    if ctx["mode"] == "prop_sim":
        ended = conn.execute(
            "SELECT 1 FROM prop_sim_days WHERE account_id = ? AND breached = 1 "
            "AND breach_reason LIKE 'max_drawdown%'", (p["account_id"],)).fetchone()
        if ended:
            return False, "prop_sim_account_ended"
        today_row = conn.execute(
            "SELECT breached FROM prop_sim_days WHERE account_id = ? AND day = ? "
            "ORDER BY id DESC LIMIT 1", (p["account_id"], day)).fetchone()
        if today_row and today_row[0] == 1:
            return False, "prop_sim_breach_today"
    return True, None


def _c_risk(conn, p, ctx):
    if not ctx["adds"]:
        return True, "reducing_order"
    lim = _limits(conn, p["account_id"])
    if lim is None:
        return False, "no_limits"
    risk_pct, _, _, max_lev, require_stop = lim
    lev = p.get("leverage")
    if lev is not None and lev > max_lev + EPS:
        return False, "over_max_leverage"
    if require_stop:
        if p.get("stop_price") is None:
            return False, "stop_required"
        risk = p.get("risk_cents")
        if isinstance(risk, bool) or not isinstance(risk, (int, float)) or risk < 0:
            return False, "risk_unknown"
        balance = _balance(conn, p["account_id"])
        if balance <= 0:
            return False, "no_balance"
        if risk * 100 > risk_pct * balance:
            return False, "over_risk_per_trade"
    return True, None


def _underlying(conn, instrument):
    row = conn.execute("SELECT underlying FROM instrument_groups WHERE instrument = ?", (instrument,)).fetchone()
    return row[0] if row else instrument


def _hedge_key(conn, firm, instrument):
    """What counts as 'the same market' for hedging: the firm's correlation group if it has one
    (Lucid: all equity index futures, all metals, all energies), else the underlying contract."""
    row = conn.execute("SELECT group_name FROM correlation_groups WHERE firm = ? AND instrument = ?",
                       (firm, instrument)).fetchone()
    return row[0] if row else _underlying(conn, instrument)


def _c_lucid_loss(conn, p, ctx):
    """Lucid accounts only: intraday trailing max loss and daily loss, with the safety buffer."""
    if not ctx["adds"]:
        return True, "reducing_order"
    return lr.loss_check(conn, p["account_id"], ctx["now"])


def _c_lucid_size_hours(conn, p, ctx):
    """Lucid accounts only: no new risk near or after the close, and the combined size cap."""
    if not ctx["adds"]:
        return True, "reducing_order"
    r = lr.rules(conn, p["account_id"])
    if r is None:
        return True, "not_a_lucid_account"
    h = lr.hours_state(conn, p["account_id"], ctx["now"])
    if h["closed"]:
        return False, "lucid_market_closed"
    if h["block_new"]:
        return False, "lucid_near_close"
    return lr.size_check(conn, p["account_id"], p["instrument"], ctx["resulting"], r)


def _c_prop_cross_account(conn, p, ctx):
    """Rules that only exist when there are several accounts at the same prop firm.
    (a) no opposite position in the same market on another account of the firm (hedging)
    (b) total margin in use across the firm's accounts stays under the firm cap
    Only orders that add risk are checked, so exits are never blocked. Positions come from fills:
    an approved order that has not filled yet is not seen by this check."""
    if not ctx["adds"]:
        return True, "reducing_order"
    me = conn.execute("SELECT firm FROM prop_accounts_current WHERE account_id = ?", (p["account_id"],)).fetchone()
    if me is None:
        return True, "not_a_prop_account"
    firm = me[0]
    caps = conn.execute("SELECT max_total_margin_cents, hedging_allowed FROM prop_firm_caps_current WHERE firm = ?",
                        (firm,)).fetchone()
    others = [r[0] for r in conn.execute(
        "SELECT account_id FROM prop_accounts_current WHERE firm = ? AND account_id != ?", (firm, p["account_id"]))]
    if caps is None:
        return False, "prop_firm_rules_missing"
    max_margin, hedging_allowed = caps
    if others and not hedging_allowed:
        mine = _hedge_key(conn, firm, p["instrument"])
        direction = 1 if p["side"] == "buy" else -1
        for acct in others:
            for instrument, net in conn.execute(
                    "SELECT instrument, net_quantity FROM open_positions WHERE account_id = ?", (acct,)):
                if _hedge_key(conn, firm, instrument) == mine and net * direction < 0:
                    return False, "prop_hedge_across_accounts"
    if max_margin is not None:
        in_use = 0
        for (acct,) in conn.execute("SELECT account_id FROM prop_accounts_current WHERE firm = ?", (firm,)):
            row = conn.execute("SELECT committed_cents FROM committed_capital WHERE account_id = ?", (acct,)).fetchone()
            in_use += row[0] if row else 0
        mpu = p.get("margin_per_unit_cents")
        if isinstance(mpu, bool) or not isinstance(mpu, (int, float)) or mpu < 0:
            return False, "missing_margin"
        if in_use + int(math.ceil(ctx["extra"] * mpu - EPS)) > max_margin:
            return False, "over_firm_total_margin"
    return True, None


CHECKS = (
    (0, "request", _c_request),
    (1, "pause", _c_pause),
    (2, "live_go_ahead", _c_go_ahead),
    (3, "idempotency", _c_idempotency),
    (4, "event_blackout", _c_blackout),
    (5, "instrument_cap", _c_instrument_cap),
    (6, "remaining_budget", _c_budget),
    (7, "loss_limits", _c_loss_limits),
    (8, "risk_per_trade", _c_risk),
    (9, "prop_cross_account", _c_prop_cross_account),
    (10, "lucid_loss", _c_lucid_loss),
    (11, "lucid_size_hours", _c_lucid_size_hours),
)


def _record(conn, p, now, decision, reasons, checks):
    """Write the decision. A repeated order_uid is logged but never inserted twice."""
    if conn.execute("SELECT 1 FROM orders WHERE order_uid = ?", (p.get("order_uid"),)).fetchone():
        conn.execute(
            "INSERT INTO log_events (ts, account_id, actor, kind, reasoning, detail) VALUES (?,?,?,?,?,?)",
            (now, p.get("account_id"), "circuit_breaker", "error", "duplicate order_uid refused",
             json.dumps({"order_uid": p.get("order_uid"), "reasons": reasons})))
        return None
    values = [p.get(c) for c in ORDER_COLUMNS]
    cur = conn.execute(
        "INSERT INTO orders (order_uid, ts, account_id, strategy_id, market_condition, proposed_by, "
        "instrument, side, quantity, entry_price, stop_price, leverage, margin_per_unit_cents, "
        "risk_cents, reasoning, decision, refusal_reasons, checks) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [p["order_uid"], now, p["account_id"], *values, decision,
         json.dumps(reasons) if reasons else None, json.dumps(checks)])
    return cur.lastrowid


def evaluate(conn, proposal, now=None):
    """Decide one order request. Returns {decision, order_id, reasons, checks}."""
    now = now or _utc_now()
    if conn.in_transaction:
        raise RuntimeError("evaluate needs its own transaction: commit or roll back first")
    conn.execute("BEGIN IMMEDIATE")      # checks and the insert happen under one write lock
    ctx = {"now": now}
    checks, reasons = [], []
    try:
        for number, name, fn in CHECKS:
            ok, note = fn(conn, proposal, ctx)
            checks.append({"check": number, "name": name, "ok": ok, "note": note})
            if not ok:
                reasons.append(note)
                break
    except Exception as exc:             # fail closed: any surprise is a refusal
        checks.append({"check": "error", "name": "breaker_error", "ok": False, "note": repr(exc)})
        reasons.append("breaker_error: " + repr(exc))
    decision = "refused" if reasons else "approved"
    try:
        order_id = _record(conn, proposal, now, decision, reasons, checks)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        decision, order_id = "refused", None
        reasons.append("record_failed: " + repr(exc))
    return {"decision": decision, "order_id": order_id, "reasons": reasons, "checks": checks}
