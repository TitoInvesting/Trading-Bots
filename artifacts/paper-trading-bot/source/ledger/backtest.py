"""Backtest harness (2026-11-16). Runs a bot through the SAME code as paper trading (runner, circuit breaker, paper
broker, ledger) on stored bars, in a throw-away in-memory ledger. Nothing here touches the real ledger.

Honesty rules built in (from the Aronson, Bailey, López de Prado, Colby and Halls-Moore notes):
  * No look-ahead: a bot only sees bars up to the current one, and by default an order signalled on bar t fills at the
    OPEN of bar t+1 (fill_at="next_open"), never at a price from the same bar.
  * Costs on: fees per contract and slippage ticks come from instruments.py / paper_broker.py (placeholders until the
    firm's numbers are loaded); a backtest with costs set to zero is labelled as such.
  * Walk-forward: parameters are chosen on earlier data only, and ONLY the unseen test segments are reported.
  * Trial counting: every parameter set tried counts as a variant, so the t-stat needed to call it proven rises.
  * Placebo test: the same bot on shuffled copies of the same data shows how often luck alone would do as well.
Bars are dicts {ts,o,h,l,c}. Until real history is loaded, results from synthetic bars mean nothing about markets.
"""
import contextlib
import hashlib
import json
import itertools
import os
import random
import tempfile

import bots as botmod
import instruments as ins
import ledger_chain as lc
import market_data as md
import paper_broker as pb
import runner as rn
import scorecards as sc
import setup_paper as sp


# Cost profiles for the stress run. ALL numbers are placeholders until your real platform's fees are known.
# optimistic = what the simulator does today; pessimistic = a bad but plausible day-to-day.
PROFILES = {
    "optimistic":  dict(slippage_ticks=1, fee_cents=50,  stop_extra_ticks=0, vol_slip_bar_ticks=None),
    "base":        dict(slippage_ticks=1, fee_cents=100, stop_extra_ticks=1, vol_slip_bar_ticks=20),
    "pessimistic": dict(slippage_ticks=2, fee_cents=150, stop_extra_ticks=2, vol_slip_bar_ticks=10),
}


@contextlib.contextmanager
def costs(slippage_ticks=None, fee_cents=None, stop_extra_ticks=None, vol_slip_bar_ticks=None):
    """Temporarily override slippage and per-contract fees; restores them on exit."""
    old_slip, old_stop, old_vol = pb.SLIPPAGE_TICKS, pb.STOP_EXTRA_TICKS, pb.VOL_SLIP_BAR_TICKS
    old_fees = {k: v["fee_cents"] for k, v in ins.SPECS.items()}
    try:
        if slippage_ticks is not None:
            pb.SLIPPAGE_TICKS = slippage_ticks
        if stop_extra_ticks is not None:
            pb.STOP_EXTRA_TICKS = stop_extra_ticks
        if vol_slip_bar_ticks is not None:
            pb.VOL_SLIP_BAR_TICKS = vol_slip_bar_ticks
        if fee_cents is not None:
            for v in ins.SPECS.values():
                v["fee_cents"] = fee_cents
        yield
    finally:
        pb.SLIPPAGE_TICKS, pb.STOP_EXTRA_TICKS, pb.VOL_SLIP_BAR_TICKS = old_slip, old_stop, old_vol
        for k, v in old_fees.items():
            ins.SPECS[k]["fee_cents"] = v


def make_trend_bot(instrument, params):
    return botmod.TrendBot(f"trend-{instrument.lower()}", instrument, **params)


def make_pullback_bot(instrument, params):
    return botmod.PullbackBot(f"pullback-{instrument.lower()}", instrument, **params)


def run_backtest(bars_by_inst, params, make_bot=make_trend_bot, trade_from=None, fill_at="next_open",
                 ignore_loss_limits=True, size_cents=5_000_000, risk_per_trade_pct=0.5, cap=5):
    """Run one parameter set. Returns dict(trips, pnls, stats). ignore_loss_limits=True measures the raw strategy
    (the daily-loss and drawdown pauses would otherwise end a long run at the first bad day)."""
    conn = sp.init_db(":memory:")
    try:
        insts = list(bars_by_inst)
        lim = dict(daily_loss_pct=1000.0, max_drawdown_pct=1000.0) if ignore_loss_limits else {}
        acct = sp.create_paper_account(conn, size_cents=size_cents, instruments=insts, cap=cap,
                                       risk_per_trade_pct=risk_per_trade_pct, now="2000-01-01T00:00:00Z", **lim)
        conn.execute("INSERT INTO instructions (ts, kind, payload, issued_by) VALUES (?,?,?,?)",
                     ("2000-01-02T00:00:00Z", "resume", "{}", "user"))
        conn.commit()
        feed = md.ReplayFeed(bars_by_inst)
        hb = os.path.join(tempfile.mkdtemp(), "hb.json")
        runner = rn.Runner(conn, feed, [(acct, [make_bot(i, params) for i in insts])], notes_dir=None,
                           heartbeat_path=hb, fill_at=fill_at, trade_from=trade_from)
        while feed.pos + 1 < feed.length:
            runner.cycle()                                   # each cycle advances the feed by one bar
            if runner.last_error:
                raise RuntimeError(runner.last_error)
        trips = [t for t in sc.round_trips(conn) if trade_from is None or t["open_ts"] >= trade_from]
        pnls = [t["pnl_cents"] for t in trips]
        return dict(trips=trips, pnls=pnls, params=dict(params))
    finally:
        conn.close()


def grid(**axes):
    """grid(channel=[10,20], atr_mult=[2,3]) -> list of parameter dicts."""
    keys = list(axes)
    return [dict(zip(keys, vals)) for vals in itertools.product(*axes.values())]


def walk_forward(bars_by_inst, param_grid, train_bars, test_bars, warmup=60, min_train_trades=5,
                 make_bot=make_trend_bot, fill_at="next_open"):
    """Anchored walk-forward: fold k trains on bars [0, train_bars + k*test_bars) and tests on the next test_bars.
    The best training parameter set (by total P&L after costs, at least min_train_trades) is run on the unseen
    segment. Only the unseen segments are stitched into the reported result."""
    n = len(next(iter(bars_by_inst.values())))
    folds, oos_pnls, tried = [], [], 0
    k = 0
    while train_bars + (k + 1) * test_bars <= n:
        train_end = train_bars + k * test_bars
        test_end = train_end + test_bars
        train_slice = {i: b[:train_end] for i, b in bars_by_inst.items()}
        best, best_pnl, train_results = None, None, []
        for params in param_grid:
            res = run_backtest(train_slice, params, make_bot=make_bot, fill_at=fill_at)
            tried += 1
            total = sum(res["pnls"])
            train_results.append((params, len(res["pnls"]), total))
            if len(res["pnls"]) >= min_train_trades and (best_pnl is None or total > best_pnl):
                best, best_pnl = params, total
        if best is None:
            folds.append(dict(fold=k, chosen=None, note="no parameter set had enough training trades", n_test_trades=0))
        else:
            test_slice = {i: b[max(0, train_end - warmup):test_end] for i, b in bars_by_inst.items()}
            first_test_ts = next(iter(bars_by_inst.values()))[train_end]["ts"]
            res = run_backtest(test_slice, best, make_bot=make_bot, trade_from=first_test_ts, fill_at=fill_at)
            oos_pnls += res["pnls"]
            folds.append(dict(fold=k, chosen=best, train_total_cents=best_pnl, n_test_trades=len(res["pnls"]),
                              test_total_cents=sum(res["pnls"])))
        k += 1
    result = sc.stats(oos_pnls, variants=len(param_grid))
    return dict(folds=folds, oos_pnls=oos_pnls, stats=result, variants_tried=len(param_grid), param_sets_run=tried)


def _shuffled(bars, rng):
    """Same bars, bar-to-bar moves in random order (breaks time structure, keeps the distribution of moves)."""
    units, prev = [], bars[0]["o"]
    for b in bars:
        units.append((b["o"] / prev, b["h"] / b["o"], b["l"] / b["o"], b["c"] / b["o"]))
        prev = b["c"]
    rng.shuffle(units)
    out, prev = [], bars[0]["o"]
    for b, (go, gh, gl, gc) in zip(bars, units):
        o = prev * go
        out.append(dict(ts=b["ts"], o=round(o, 4), h=round(o * gh, 4), l=round(o * gl, 4), c=round(o * gc, 4)))
        prev = o * gc
    return out


def placebo_test(bars_by_inst, params, runs=30, seed=1, make_bot=make_trend_bot, fill_at="next_open"):
    """Run the SAME parameters on shuffled copies of the data. p_value = share of shuffled runs that did at least as
    well (total P&L) as the real data. WARNING: only valid for parameters fixed BEFORE looking at this data. If the
    parameters were tuned on it, this test is biased in the strategy's favor (it looked 'significant' on pure random
    data during testing). For tuned strategies use placebo_walk_forward instead."""
    real = sum(run_backtest(bars_by_inst, params, make_bot=make_bot, fill_at=fill_at)["pnls"])
    rng = random.Random(seed)
    totals = []
    for _ in range(runs):
        shuffled = {i: _shuffled(b, rng) for i, b in bars_by_inst.items()}
        totals.append(sum(run_backtest(shuffled, params, make_bot=make_bot, fill_at=fill_at)["pnls"]))
    as_good = sum(1 for t in totals if t >= real)
    return dict(real_total_cents=real, shuffled_totals=totals, runs=runs, seed=seed, p_value=(as_good + 1) / (runs + 1))


def placebo_walk_forward(bars_by_inst, param_grid, train_bars, test_bars, runs=10, seed=1, warmup=60):
    """Permutation test of the WHOLE procedure (parameter search included): shuffle the data, rerun the walk-forward,
    and see how often luck alone gives an out-of-sample total at least as good as the real one. Slow: roughly
    (runs + 1) full walk-forwards. The smallest possible p-value is 1 / (runs + 1)."""
    real = sum(walk_forward(bars_by_inst, param_grid, train_bars, test_bars, warmup)["oos_pnls"])
    rng = random.Random(seed)
    totals = []
    for _ in range(runs):
        shuffled = {i: _shuffled(b, rng) for i, b in bars_by_inst.items()}
        totals.append(sum(walk_forward(shuffled, param_grid, train_bars, test_bars, warmup)["oos_pnls"]))
    as_good = sum(1 for t in totals if t >= real)
    return dict(real_oos_total_cents=real, shuffled_oos_totals=totals, runs=runs, seed=seed, p_value=(as_good + 1) / (runs + 1))


def report(bars_by_inst, param_grid, train_bars, test_bars, placebo_runs=10, label=""):
    """Plain-language walk-forward + placebo report (a list of lines)."""
    wf = walk_forward(bars_by_inst, param_grid, train_bars, test_bars)
    lines = [f"Walk-forward backtest{(' (' + label + ')') if label else ''}: {len(wf['folds'])} unseen test segments, "
             f"{wf['variants_tried']} parameter sets tried. Costs: {pb.SLIPPAGE_TICKS} tick slippage and placeholder fees."]
    for f in wf["folds"]:
        if f["chosen"] is None:
            lines.append(f"  segment {f['fold'] + 1}: {f['note']}")
        else:
            lines.append(f"  segment {f['fold'] + 1}: chose {f['chosen']}; training ${f['train_total_cents'] / 100:,.0f}; "
                         f"unseen test ${f['test_total_cents'] / 100:,.0f} over {f['n_test_trades']} trades")
    lines += sc.report_lines([dict(strategy="walk-forward result", market="backtest", **wf["stats"])])
    if placebo_runs:
        pl = placebo_walk_forward(bars_by_inst, param_grid, train_bars, test_bars, runs=placebo_runs)
        lines.append(f"Placebo test of the whole procedure (shuffled data, parameter search repeated): luck alone matched or "
                     f"beat the real unseen-segment total in {pl['p_value']:.0%} of {pl['runs']} runs (small is better; "
                     f"the smallest possible is {1 / (pl['runs'] + 1):.0%}).")
    return lines


def cost_stress(bars_by_inst, params, make_bot=make_trend_bot):
    """Run one parameter set under each cost profile. Returns {profile: dict(total_cents, n_trades)} plus a verdict:
    'survives' only if it still makes money under the pessimistic profile. A strategy that needs perfect fills is
    not an edge, it is a fill assumption."""
    out = {}
    for name, prof in PROFILES.items():
        with costs(**prof):
            res = run_backtest(bars_by_inst, params, make_bot=make_bot)
        out[name] = dict(total_cents=sum(res["pnls"]), n_trades=len(res["pnls"]))
    out["survives_pessimistic"] = out["pessimistic"]["total_cents"] > 0 and out["pessimistic"]["n_trades"] > 0
    return out


def cost_stress_lines(result):
    lines = ["Cost stress (placeholder costs): the same strategy under three fill-cost profiles."]
    for name in PROFILES:
        r = result[name]
        lines.append(f"  {name}: ${r['total_cents'] / 100:,.0f} over {r['n_trades']} trades "
                     f"({PROFILES[name]['slippage_ticks']} tick slippage, ${PROFILES[name]['fee_cents'] / 100:.2f} fee per side)")
    lines.append("  Verdict: " + ("still makes money under pessimistic costs." if result["survives_pessimistic"]
                                  else "does NOT make money under pessimistic costs: treat any edge as unproven."))
    return lines


# ---- holdout: data the tuning never sees, tested once ---------------------------------------------------------

class HoldoutAlreadyUsed(Exception):
    pass


def split_holdout(bars_by_inst, frac=0.2):
    """Chronological split. Returns (development_bars, cut_index). Tune, walk-forward and pick parameters on the
    development bars ONLY. The last `frac` of the bars is the holdout: look at it once, at the very end."""
    n = len(next(iter(bars_by_inst.values())))
    cut = int(n * (1 - frac))
    return {i: b[:cut] for i, b in bars_by_inst.items()}, cut


def _holdout_fingerprint(bars_by_inst, frac):
    first = next(iter(bars_by_inst.values()))
    raw = "|".join(sorted(bars_by_inst)) + f"|{first[0]['ts']}|{first[-1]['ts']}|{len(first)}|{frac}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def holdout_test(conn, bars_by_inst, params, strategy_name, frac=0.2, warmup=60, make_bot=make_trend_bot, now=None):
    """ONE look at the holdout for one named strategy. A second look at the same data under the same name is
    refused (tweaking after you saw the result is how holdouts get ruined). Every look at the same holdout, by any
    strategy, raises the statistics bar for the next one, because each look is another chance to get lucky.
    Costs: base profile for the statistics, pessimistic profile as a second check. Logged in log_events."""
    cut = int(len(next(iter(bars_by_inst.values()))) * (1 - frac))
    fp = _holdout_fingerprint(bars_by_inst, frac)
    prior = []
    for (detail,) in conn.execute("SELECT detail FROM log_events WHERE actor = 'holdout' AND kind = 'note'"):
        d = json.loads(detail)
        if d.get("fingerprint") == fp:
            prior.append(d)
    if any(d["strategy"] == strategy_name for d in prior):
        raise HoldoutAlreadyUsed(f"'{strategy_name}' already used this holdout. A second look is refused: "
                                 "use new data, or a genuinely new strategy under a new name.")
    first_ts = next(iter(bars_by_inst.values()))[cut]["ts"]
    sliced = {i: b[max(0, cut - warmup):] for i, b in bars_by_inst.items()}
    with costs(**PROFILES["base"]):
        base = run_backtest(sliced, params, make_bot=make_bot, trade_from=first_ts)
    with costs(**PROFILES["pessimistic"]):
        pess = run_backtest(sliced, params, make_bot=make_bot, trade_from=first_ts)
    st = sc.stats(base["pnls"], variants=1 + len(prior))
    passed = bool(st["counts_as_proven"]) and sum(pess["pnls"]) > 0
    detail = dict(fingerprint=fp, strategy=strategy_name, params=params, frac=frac, n_trades=len(base["pnls"]),
                  base_total_cents=sum(base["pnls"]), pessimistic_total_cents=sum(pess["pnls"]),
                  required_t=st["required_t"], t_stat=st["t_stat"], passed=passed)
    conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning, detail) VALUES (?,?,?,?,?)",
                 (now or lc.utc_now(), "holdout", "note", f"holdout test for {strategy_name}: {'passed' if passed else 'not passed'}",
                  json.dumps(detail)))
    conn.commit()
    return dict(passed=passed, stats=st, base_total_cents=sum(base["pnls"]), pessimistic_total_cents=sum(pess["pnls"]),
                n_trades=len(base["pnls"]), prior_looks=len(prior), detail=detail)


def holdout_lines(res, name=""):
    st = res["stats"]
    lines = [f"Holdout test{(' for ' + name) if name else ''}: data the tuning never saw, looked at once "
             f"({res['prior_looks']} earlier look(s) at this same holdout; each one raises the bar).",
             f"  {res['n_trades']} trades, base costs ${res['base_total_cents'] / 100:,.0f}, "
             f"pessimistic costs ${res['pessimistic_total_cents'] / 100:,.0f} (placeholder costs).",
             f"  Statistics: {st['verdict']}; t-stat {st['t_stat'] if st['t_stat'] is None else round(st['t_stat'], 2)} "
             f"needs {round(st['required_t'], 2)}."]
    lines.append("  Verdict: " + ("PASSED: positive under pessimistic costs and over the statistics bar. Still not a go-live decision."
                                  if res["passed"] else "NOT passed. Do not tweak and re-test this strategy on the same holdout."))
    return lines
