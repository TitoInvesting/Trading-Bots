"""Paper broker (2026-11-16): simulated fills, average-cost positions, realized P&L, stop fills.

Everything money-related goes into the ledger (fills table + hash-chained entries). Fills are idempotent:
an order that already has a fill is never filled twice. Slippage and fees are PLACEHOLDERS (see instruments.py).
"""
import circuit_breaker as cb
import instruments as ins
import ledger_chain as lc

EPS = 1e-9
SLIPPAGE_TICKS = 1          # placeholder: one tick against us on every market fill
STOP_EXTRA_TICKS = 0        # a stop becomes a market order in a fast market: extra ticks on stop exits (0 = off)
VOL_SLIP_BAR_TICKS = None   # one extra tick per this many ticks of bar range (None = off): wilder bars fill worse


def _apply(net, avg, signed_qty, price):
    """Average-cost position update. Returns (new_net, new_avg, realized_points)."""
    if abs(net) < EPS or net * signed_qty > 0:
        new = net + signed_qty
        return new, (avg * abs(net) + price * abs(signed_qty)) / abs(new), 0.0
    closing = min(abs(signed_qty), abs(net))
    realized = (price - avg) * closing * (1 if net > 0 else -1)
    new = net + signed_qty
    if abs(new) < EPS:
        return 0.0, 0.0, realized
    if new * net > 0:
        return new, avg, realized
    return new, price, realized


def position_state(conn, account_id, instrument):
    net, avg = 0.0, 0.0
    for side, q, price in conn.execute(
            "SELECT o.side, f.quantity, f.price FROM fills f JOIN orders o ON o.id = f.order_id "
            "WHERE o.account_id = ? AND o.instrument = ? ORDER BY f.id", (account_id, instrument)):
        net, avg, _ = _apply(net, avg, q if side == "buy" else -q, price)
    return net, avg


def fill_price(side, price, instrument, slippage_ticks=None, bar=None, stop=False):
    """Price after slippage. Module settings are read at call time so a backtest can change them.
    `stop=True` adds STOP_EXTRA_TICKS; a `bar` adds one tick per VOL_SLIP_BAR_TICKS ticks of that bar's range."""
    if slippage_ticks is None:
        slippage_ticks = SLIPPAGE_TICKS
    tick = ins.spec(instrument)["tick"]
    if stop:
        slippage_ticks += STOP_EXTRA_TICKS
    if bar is not None and VOL_SLIP_BAR_TICKS:
        slippage_ticks += int((bar["h"] - bar["l"]) / tick // VOL_SLIP_BAR_TICKS)
    return price + slippage_ticks * tick if side == "buy" else price - slippage_ticks * tick


def execute(conn, order_id, price, now):
    """Fill one approved order completely at `price`. Returns a summary dict, or None if already filled."""
    row = conn.execute("SELECT account_id, instrument, side, quantity, decision FROM orders WHERE id = ?",
                       (order_id,)).fetchone()
    if row is None or row[4] != "approved":
        raise ValueError("only approved orders can be filled")
    acct, inst, side, qty, _ = row
    if conn.execute("SELECT 1 FROM fills WHERE order_id = ?", (order_id,)).fetchone():
        return None
    spec = ins.spec(inst)
    net, avg = position_state(conn, acct, inst)
    _, _, points = _apply(net, avg, qty if side == "buy" else -qty, price)
    realized = int(round(points * spec["point_value"] * 100))
    fee = (int(round(abs(price * qty) * spec["point_value"] * spec["fee_bps"] / 100.0))
           if spec.get("fee_bps", 0) > 0 else int(round(spec["fee_cents"] * qty)))
    conn.execute("INSERT INTO fills (order_id, ts, quantity, price, fee_cents) VALUES (?,?,?,?,?)",
                 (order_id, now, qty, price, fee))
    conn.commit()
    if realized:
        lc.append_entry(conn, ts=now, account_id=acct, entry_type="realized_pnl", amount_cents=realized,
                        order_id=order_id, reasoning=f"{inst} {side} {qty} @ {price}")
    if fee:
        lc.append_entry(conn, ts=now, account_id=acct, entry_type="fee", amount_cents=-fee, order_id=order_id,
                        reasoning="paper fee (placeholder)")
    return dict(order_id=order_id, price=price, realized_cents=realized, fee_cents=fee)


def flatten_all(conn, account_id, bars, now, reason="watchdog flatten"):
    """Close paper positions through the breaker; report missing prices and refusals."""
    results = []
    positions = conn.execute("SELECT instrument FROM open_positions WHERE account_id = ?",
                             (account_id,)).fetchall()
    for (inst,) in positions:
        net, _ = position_state(conn, account_id, inst)
        if abs(net) < EPS:
            continue
        bar = bars.get(inst)
        if bar is None:
            results.append({"instrument": inst, "refused": ["no_bar_price"]})
            continue
        side = "sell" if net > 0 else "buy"
        px = fill_price(side, bar["c"], inst, bar=bar)
        proposal = dict(order_uid=f"flatten-{account_id}-{inst}-{bar['ts']}", account_id=account_id,
                        proposed_by="watchdog", instrument=inst, side=side, quantity=abs(net),
                        entry_price=px, stop_price=None, leverage=None, margin_per_unit_cents=0,
                        risk_cents=0, reasoning=reason)
        res = cb.evaluate(conn, proposal, now=now)
        if res["decision"] == "approved":
            fill = execute(conn, res["order_id"], px, now)
            results.append({"instrument": inst, "fill": fill})
        else:
            results.append({"instrument": inst, "refused": res["reasons"]})
    return results


def open_pnl_cents(conn, account_id, last_prices):
    """Open profit/loss in cents, marked at the latest prices (dict instrument -> price)."""
    total = 0
    for (inst,) in conn.execute("SELECT instrument FROM open_positions WHERE account_id = ?", (account_id,)).fetchall():
        net, avg = position_state(conn, account_id, inst)
        if inst in last_prices and abs(net) > EPS:
            total += int(round((last_prices[inst] - avg) * net * ins.spec(inst)["point_value"] * 100))
    return total


def _stop_for(conn, account_id, instrument, net):
    want = "buy" if net > 0 else "sell"
    row = conn.execute("SELECT stop_price FROM orders WHERE account_id = ? AND instrument = ? AND side = ? "
                       "AND decision = 'approved' AND stop_price IS NOT NULL ORDER BY id DESC LIMIT 1",
                       (account_id, instrument, want)).fetchone()
    return row[0] if row else None


def check_stops(conn, account_id, bars, now):
    """If a bar traded through a position's stop, close it at the stop (or the open if it gapped past).
    The closing order goes through the circuit breaker like any other order."""
    results = []
    for (inst,) in conn.execute("SELECT instrument FROM open_positions WHERE account_id = ?", (account_id,)).fetchall():
        bar = bars.get(inst)
        net, _ = position_state(conn, account_id, inst)
        if bar is None or abs(net) < EPS:
            continue
        stop = _stop_for(conn, account_id, inst, net)
        if stop is None:
            continue
        hit = bar["l"] <= stop if net > 0 else bar["h"] >= stop
        if not hit:
            continue
        side = "sell" if net > 0 else "buy"
        px = min(stop, bar["o"]) if net > 0 else max(stop, bar["o"])
        px = fill_price(side, px, inst, bar=bar, stop=True)
        proposal = dict(order_uid=f"stop-{account_id}-{inst}-{bar['ts']}", account_id=account_id,
                        proposed_by="paper-broker", instrument=inst, side=side, quantity=abs(net),
                        entry_price=px, stop_price=None, leverage=None, margin_per_unit_cents=0, risk_cents=0,
                        reasoning=f"stop {stop} hit")
        res = cb.evaluate(conn, proposal, now=now)
        if res["decision"] == "approved":
            fill = execute(conn, res["order_id"], px, now)
            results.append(dict(instrument=inst, stop=stop, fill=fill))
        else:
            results.append(dict(instrument=inst, stop=stop, refused=res["reasons"]))
    return results
