"""Placeholder crypto/forex paper sizing; never executes or approves an order."""
import math
from decimal import Decimal, ROUND_FLOOR, ROUND_CEILING

import expansion_markets


def _skip(conn, account_id, actor, ts, reason):
    conn.execute("INSERT INTO log_events (ts,account_id,actor,kind,reasoning) VALUES (?,?,?,?,?)",
                 (ts, account_id, actor, "no_trade", "signal skipped: " + reason))
    conn.commit()


def entry_size(conn, account_id, actor, instrument, cur, stop, spec, risk_pct, cap, balance, side):
    """Return rounded stop/quantity/margin/risk or log a no-trade decision."""
    if "/" in instrument:
        guard = expansion_markets.check_crypto_entry(instrument, cur["ts"])
        if not guard["ok"]:
            _skip(conn, account_id, actor, cur["ts"], "; ".join(guard["reasons"]))
            return None
    elif not expansion_markets.in_forex_window(cur["ts"]):
        _skip(conn, account_id, actor, cur["ts"], "outside_forex_liquidity_window (weekend/rollover blackout)")
        return None
    tick = Decimal(str(spec["tick"]))
    stop = float((Decimal(str(stop)) / tick).to_integral_value(
        rounding=ROUND_FLOOR if side == "buy" else ROUND_CEILING) * tick)
    margin = int(round(cur["c"] * 100)) if spec.get("spot_margin") else spec["margin_cents"]
    fee_unit = max(abs(cur["c"]), abs(stop)) * spec["point_value"] * spec.get("fee_bps", 0) / 100
    per_unit = ((abs(cur["c"] - stop) + 2 * spec["tick"]) * spec["point_value"] * 100
                + 2 * fee_unit)  # reserve the default adverse entry and stop-fill ticks
    # Reserve entry costs and adverse fill ticks as well as committed cash/margin.
    cash_margin = max(margin, cur["c"] * 100) if spec.get("spot_margin") else margin
    cash_unit = cash_margin + fee_unit + spec["tick"] * spec["point_value"] * 100
    row = conn.execute("SELECT remaining_cents FROM remaining_budget WHERE account_id=?", (account_id,)).fetchone()
    available = max(0, min(balance, row[0])) if row and row[0] is not None else 0
    # The existing schema stores integer cents per unit, so a low-priced coin's
    # rounded margin can understate its actual cash cost by many cents in total.
    # Reserve exact open spot cost as well; do not change the schema or risk caps.
    import instruments
    import paper_broker
    limit = conn.execute("SELECT budget_cap_cents FROM limits WHERE account_id=? ORDER BY id DESC LIMIT 1",
                         (account_id,)).fetchone()
    reserved = 0.0
    for held, net in conn.execute("SELECT instrument,net_quantity FROM open_positions WHERE account_id=?",
                                  (account_id,)):
        held_spec = instruments.spec(held)
        if held_spec.get("spot_margin"):
            _, average = paper_broker.position_state(conn, account_id, held)
            reserved += abs(net) * average * 100
        else:
            reserved += abs(net) * held_spec["margin_cents"]
    available = min(available, max(0, min(balance, limit[0]) - reserved)) if limit else 0
    if not all(math.isfinite(v) and v > 0 for v in (per_unit, cash_unit, balance, risk_pct, cap)):
        _skip(conn, account_id, actor, cur["ts"], "no usable fractional risk/cash budget")
        return None
    size = min(balance * risk_pct / 100 * 0.9 / per_unit, available / cash_unit, cap)
    step = Decimal(str(spec["step"]))
    quantity = float((Decimal(str(size)) / step).to_integral_value(rounding=ROUND_FLOOR) * step)
    if quantity < spec["step"] or stop <= 0:
        _skip(conn, account_id, actor, cur["ts"], "fractional size below instrument step or invalid stop")
        return None
    return dict(quantity=quantity, stop=stop, margin=margin, per_unit=per_unit)
