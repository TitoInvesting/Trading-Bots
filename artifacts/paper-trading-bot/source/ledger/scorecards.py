"""Scorecards (2026-11-16): the numbers that say whether a strategy has an edge. Read-only on trades; the only
write is an appended row in `scorecards` (computed snapshots, never overwritten).

Rules built in (from the plan and the research notes):
  * Minimum sample: fewer than MIN_TRADES closed trades -> 'insufficient data', never "proven".
  * Multiple testing: the t-statistic needed to count grows with the number of variants tested (Bonferroni on a
    two-sided 5% test). Variants = strategies in the same family (a root and the variants whose parent it is).
  * Per-trade Sharpe and t-stat only (no annualizing: paper history is too short to annualize honestly).
  * Risk of ruin by bootstrap: resample the strategy's own trades; the seed is stored with the result.
  * Scorecards are per strategy and per market, never blended.
  * counts_as_proven is a statistical test only. It is NOT a live go-ahead; Tito decides that.
"""
import math
import random
from statistics import NormalDist, mean, stdev

import circuit_breaker as cb  # noqa: F401  (kept for parity with other modules)
import ledger_chain as lc

MIN_TRADES = 30
EPS = 1e-9


# ---- trades from fills ------------------------------------------------------------------------

def round_trips(conn, account_id=None):
    """Closed round trips (position goes from flat back to flat), newest last.
    Each: bot (who opened it), account_id, instrument, direction, open_ts, close_ts, pnl_cents (realized + fees),
    risk_cents (the opening order's stop risk) and r_multiple (pnl / risk, None if risk unknown)."""
    where, args = "", []
    if account_id is not None:
        where, args = "WHERE o.account_id = ?", [account_id]
    rows = conn.execute(
        "SELECT f.id, f.ts, f.quantity, f.price, o.id, o.account_id, o.instrument, o.side, o.proposed_by, o.risk_cents, "
        "COALESCE((SELECT SUM(e.amount_cents) FROM entries e WHERE e.order_id = o.id "
        "AND e.entry_type IN ('realized_pnl','fee','funding')), 0) "
        f"FROM fills f JOIN orders o ON o.id = f.order_id {where} ORDER BY f.id", args).fetchall()
    state, trips = {}, []
    for fid, ts, q, price, oid, acct, inst, side, bot, risk, pnl in rows:
        key = (acct, inst)
        signed = q if side == "buy" else -q
        cur = state.get(key)
        if cur is None:
            cur = dict(bot=bot, account_id=acct, instrument=inst, direction=1 if signed > 0 else -1,
                       open_ts=ts, net=0.0, pnl=0, risk=risk or 0)
            state[key] = cur
        cur["net"] += signed
        cur["pnl"] += pnl
        if abs(cur["net"]) < EPS:
            trips.append(dict(bot=cur["bot"], account_id=acct, instrument=inst,
                              direction="long" if cur["direction"] > 0 else "short", open_ts=cur["open_ts"], close_ts=ts,
                              pnl_cents=cur["pnl"], risk_cents=cur["risk"],
                              r_multiple=(cur["pnl"] / cur["risk"]) if cur["risk"] else None))
            del state[key]
    return trips


# ---- statistics (pure functions, easy to test) --------------------------------------------------

def required_t(variants, alpha=0.05):
    """t needed to count as proven given how many variants were tried (two-sided, Bonferroni, normal approx)."""
    return NormalDist().inv_cdf(1 - alpha / (2 * max(1, variants)))


def max_drawdown(pnls):
    peak = running = worst = 0
    for p in pnls:
        running += p
        peak = max(peak, running)
        worst = max(worst, peak - running)
    return worst


def risk_of_ruin(pnls, ruin_cents, horizon=100, paths=2000, seed=1):
    """Probability that resampled paths of `horizon` trades lose `ruin_cents` from their running peak."""
    if len(pnls) < 2 or ruin_cents <= 0:
        return None
    rng = random.Random(seed)
    hit = 0
    for _ in range(paths):
        peak = running = 0
        for _ in range(horizon):
            running += rng.choice(pnls)
            peak = max(peak, running)
            if peak - running >= ruin_cents:
                hit += 1
                break
    return hit / paths


def stats(pnls, variants=1, ruin_cents=None, seed=1):
    n = len(pnls)
    out = dict(n_trades=n, variants_tested=variants, required_t=required_t(variants), min_trades=MIN_TRADES)
    if n == 0:
        return dict(out, verdict="insufficient data", win_rate=None, t_stat=None, counts_as_proven=0)
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    out["win_rate"] = len(wins) / n
    out["avg_win_cents"] = mean(wins) if wins else 0
    out["avg_loss_cents"] = mean(losses) if losses else 0
    out["payoff_ratio"] = (out["avg_win_cents"] / -out["avg_loss_cents"]) if losses and wins else None
    out["profit_factor"] = (sum(wins) / -sum(losses)) if losses else None
    out["expectancy_cents"] = mean(pnls)
    out["total_cents"] = sum(pnls)
    out["max_drawdown_cents"] = max_drawdown(pnls)
    sd = stdev(pnls) if n > 1 else 0
    out["sharpe_per_trade"] = (mean(pnls) / sd) if sd > EPS else None
    out["t_stat"] = (mean(pnls) / (sd / math.sqrt(n))) if sd > EPS else None
    out["risk_of_ruin"] = risk_of_ruin(pnls, ruin_cents, seed=seed) if (ruin_cents and n >= MIN_TRADES) else None
    out["ruin_seed"] = seed
    if n < MIN_TRADES:
        out.update(verdict=f"insufficient data ({n} of {MIN_TRADES} trades)", counts_as_proven=0)
    elif out["t_stat"] is not None and out["t_stat"] >= out["required_t"] and out["expectancy_cents"] > 0:
        out.update(verdict="passes the statistics test (not a go-live decision)", counts_as_proven=1)
    else:
        out.update(verdict="no proven edge yet", counts_as_proven=0)
    return out


# ---- families, snapshots, report -----------------------------------------------------------------

def ensure_strategy(conn, name, parent_name=None, variant_label=None, now=None):
    row = conn.execute("SELECT id FROM strategies WHERE name = ? AND IFNULL(variant_label,'') = IFNULL(?,'') "
                       "ORDER BY id LIMIT 1", (name, variant_label)).fetchone()
    if row:
        return row[0]
    parent = None
    if parent_name:
        p = conn.execute("SELECT id FROM strategies WHERE name = ? ORDER BY id LIMIT 1", (parent_name,)).fetchone()
        parent = p[0] if p else None
    cur = conn.execute("INSERT INTO strategies (name, parent_id, variant_label, created_ts) VALUES (?,?,?,?)",
                       (name, parent, variant_label, now or lc.utc_now()))
    conn.commit()
    return cur.lastrowid


def variants_in_family(conn, strategy_id):
    root = strategy_id
    while True:
        p = conn.execute("SELECT parent_id FROM strategies WHERE id = ?", (root,)).fetchone()
        if not p or p[0] is None:
            break
        root = p[0]
    return conn.execute("SELECT COUNT(*) FROM strategies WHERE id = ? OR parent_id = ?", (root, root)).fetchone()[0]


def _ruin_cents(conn, account_id):
    row = conn.execute("SELECT max_drawdown_pct, budget_cap_cents FROM limits WHERE account_id = ? "
                       "ORDER BY id DESC LIMIT 1", (account_id,)).fetchone()
    return int(row[0] / 100 * row[1]) if row else None


def compute(conn, account_id=None, *, register=True):
    """List of per-strategy, per-market results (no database writes except creating strategy rows)."""
    groups = {}
    for t in round_trips(conn, account_id):
        market = conn.execute("SELECT market FROM accounts WHERE id = ?", (t["account_id"],)).fetchone()[0]
        groups.setdefault((t["bot"], market), dict(pnls=[], account_id=t["account_id"]))["pnls"].append(t["pnl_cents"])
    out = []
    for (bot, market), g in sorted(groups.items()):
        if register:
            sid = ensure_strategy(conn, bot)
        else:
            row = conn.execute("SELECT id FROM strategies WHERE name = ? AND IFNULL(variant_label,'') = '' "
                               "ORDER BY id LIMIT 1", (bot,)).fetchone()
            sid = row[0] if row else None
        res = stats(g["pnls"], variants=variants_in_family(conn, sid) if sid else 1,
                    ruin_cents=_ruin_cents(conn, g["account_id"]))
        out.append(dict(strategy=bot, strategy_id=sid, market=market, **res))
    return out


def snapshot(conn, now=None, account_id=None):
    """Append one scorecards row per strategy and market. Returns the computed list."""
    now = now or lc.utc_now()
    results = compute(conn, account_id)
    for r in results:
        rr = None
        if r.get("payoff_ratio") is not None:
            rr = r["payoff_ratio"]
        conn.execute("INSERT INTO scorecards (computed_ts, strategy_id, market, n_trades, win_rate, avg_risk_reward, sharpe, "
                     "t_stat, variants_tested, counts_as_proven) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (now, r["strategy_id"], r["market"], r["n_trades"], r.get("win_rate"), rr,
                      r.get("sharpe_per_trade"), r.get("t_stat"), r["variants_tested"], r["counts_as_proven"]))
    conn.commit()
    return results


def _dollars(cents):
    return "n/a" if cents is None else f"${cents / 100:,.2f}"


def report_lines(results):
    """Plain-language lines for the dashboard and the weekly report."""
    if not results:
        return ["No closed trades yet."]
    lines = []
    for r in results:
        if r["n_trades"] == 0:
            continue
        head = f"{r['strategy']} ({r['market']}): {r['n_trades']} trades, {r['verdict']}."
        if r.get("win_rate") is None:
            lines.append(head)
            continue
        t = "n/a" if r["t_stat"] is None else f"{r['t_stat']:.2f}"
        ror = "" if r.get("risk_of_ruin") is None else f" Chance of hitting the drawdown limit in 100 trades (resampled): {r['risk_of_ruin']:.0%}."
        lines.append(f"{head} Win rate {r['win_rate']:.0%}, average trade {_dollars(r['expectancy_cents'])}, "
                     f"worst drawdown {_dollars(r['max_drawdown_cents'])}, t-stat {t} (needs {r['required_t']:.2f} "
                     f"with {r['variants_tested']} variant(s) tried).{ror}")
    return lines or ["No closed trades yet."]
