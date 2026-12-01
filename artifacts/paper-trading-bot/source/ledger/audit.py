"""Audit agent (item 4, 2026-11-17).

Reads the ledger and writes improvement notes when something looks off. It is plain rules, no model:
cheap, repeatable, and it cannot talk itself into anything. It never changes code, limits or orders; it
only writes notes (source "audit") that Tito can send to Claude with "Copy for Claude".

Each finding has a stable title. If a note with that title is already open or sent, it is not written
again, so running the audit every day does not pile up copies.
"""
import json
from datetime import datetime, timedelta, timezone

import improvement_notes as notes
import instruments

SRC = "audit"


def _ts(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _open_titles(conn):
    rows = notes.list_notes(conn, "open") + notes.list_notes(conn, "sent_to_claude")
    return {r["title"] for r in rows}


def find_issues(conn, now=None, last_backup_ts=None, days=7):
    """Return a list of findings (dicts). Does not write anything."""
    now = now or datetime.now(timezone.utc)
    since = _ts(now - timedelta(days=days))
    day = _ts(now - timedelta(days=1))
    out = []

    # 1. A bot whose orders are mostly refused by the breaker.
    for bot, total, refused in conn.execute(
            "SELECT proposed_by, COUNT(*), SUM(decision='refused') FROM orders WHERE ts>=? "
            "GROUP BY proposed_by", (since,)).fetchall():
        if total >= 10 and refused / total > 0.5:
            reasons = {}
            for (r,) in conn.execute("SELECT refusal_reasons FROM orders WHERE proposed_by=? AND ts>=? "
                                     "AND decision='refused'", (bot, since)):
                for x in json.loads(r or "[]"):
                    reasons[str(x)[:80]] = reasons.get(str(x)[:80], 0) + 1
            top = sorted(reasons.items(), key=lambda kv: -kv[1])[:3]
            out.append(dict(
                area="strategy", severity="attention", title=f"{bot}: most orders refused by the breaker",
                what_happened=f"{refused} of {total} orders from {bot} were refused in the last {days} days. "
                              f"Top reasons: {top}.",
                suggested_change="Check whether the bot sizes or times orders against the limits it keeps hitting.",
                evidence={"bot": bot, "total": total, "refused": refused, "top_reasons": top}))

    # 2. The same actor logging errors again and again.
    for actor, n in conn.execute(
            "SELECT actor, COUNT(*) FROM log_events WHERE kind='error' AND ts>=? GROUP BY actor", (day,)):
        if n >= 5:
            sample = conn.execute("SELECT reasoning FROM log_events WHERE kind='error' AND actor=? AND ts>=? "
                                  "ORDER BY id DESC LIMIT 1", (actor, day)).fetchone()[0]
            out.append(dict(
                area="code", severity="urgent" if n >= 20 else "attention",
                title=f"{actor}: repeated errors",
                what_happened=f"{n} errors from {actor} in the last 24 hours. Latest: {sample}",
                suggested_change="Find and fix the cause. The runner survives errors, but the bot is not doing its job.",
                evidence={"actor": actor, "count_24h": n}))

    # 3. A bot that mostly sits out because it sizes to zero.
    for actor, n in conn.execute(
            "SELECT actor, COUNT(*) FROM log_events WHERE kind='no_trade' AND ts>=? GROUP BY actor", (since,)):
        sized = conn.execute("SELECT COUNT(*) FROM log_events WHERE kind='no_trade' AND actor=? AND ts>=? "
                             "AND (reasoning LIKE '%zero%' OR reasoning LIKE '%one contract risks more%')",
                             (actor, since)).fetchone()[0]
        if n >= 20 and sized / n > 0.8:
            out.append(dict(
                area="risk", severity="info", title=f"{actor}: sized to zero contracts most of the time",
                what_happened=f"{sized} of {n} no-trade decisions in {days} days were because the risk limit "
                              "allowed less than one contract.",
                suggested_change="Either the account is too small for this market's stop distance, or the stop "
                                 "multiple is too wide. Compare a smaller contract or a tighter stop in a backtest.",
                evidence={"actor": actor, "no_trade": n, "sized_to_zero": sized}))

    # 4. Placeholders that were never replaced.
    placeholders = [s for s, sp in instruments.SPECS.items()
                    if sp.get("margin_cents") == 50_000 or sp.get("fee_cents") == 50]
    if placeholders and conn.execute("SELECT COUNT(*) FROM fills").fetchone()[0] > 0:
        out.append(dict(
            area="data", severity="attention", title="Fills are using placeholder margin and fees",
            what_happened=f"Margin 500 and fee 0.50 per side are still the placeholder values for {placeholders}. "
                          "Every P&L number and scorecard so far is built on them.",
            suggested_change="Replace with the real exchange margin and the platform's actual commission.",
            evidence={"instruments": placeholders}))

    # 5. Strategies with enough trades that lose, and not by luck (latest scorecard per strategy and market).
    rows = conn.execute("SELECT strategy_id, market, n_trades, sharpe, t_stat FROM scorecards WHERE id IN "
                        "(SELECT MAX(id) FROM scorecards GROUP BY strategy_id, market)").fetchall()
    for sid, mkt, n, sh, t in rows:
        if n >= 30 and t is not None and t < -1.96:
            out.append(dict(
                area="strategy", severity="attention", title=f"Strategy {sid} on {mkt}: losing, and it is not luck",
                what_happened=f"{n} trades, per-trade Sharpe {sh}, t-stat {t:.2f}.",
                suggested_change="Consider pausing this strategy on this market and reviewing why.",
                evidence={"strategy_id": sid, "market": mkt, "n": n, "t": t}))

    # 6. No backup lately.
    if last_backup_ts is None or datetime.strptime(last_backup_ts, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc) < now - timedelta(hours=24):
        out.append(dict(
            area="other", severity="attention", title="No backup in the last 24 hours",
            what_happened=f"Last backup: {last_backup_ts or 'never'}.",
            suggested_change="Press 'Save a copy now' on the dashboard, and copy the folder off this machine.",
            evidence={"last_backup": last_backup_ts}))

    # 7. Prop accounts exist but no firm rules loaded.
    n_prop = conn.execute("SELECT COUNT(*) FROM prop_accounts").fetchone()[0]
    n_rules = conn.execute("SELECT COUNT(*) FROM lucid_rules").fetchone()[0]
    if n_prop and not n_rules:
        out.append(dict(
            area="risk", severity="urgent", title="Prop accounts exist but no Lucid rules are loaded",
            what_happened="The breaker cannot enforce firm limits it does not have.",
            suggested_change="Load the 50K Daily rules from the Lucid help center before any go-live.",
            evidence={"prop_accounts": n_prop}))
    # 8. Spending plan: over budget, close to it, or past the hard stop date (a missing plan is only flagged once
    # real costs exist).
    import spend
    st = spend.status(conn, today=now.date())
    if st["state"] in ("over", "past stop date", "warning"):
        out.append(dict(
            area="cost", severity="urgent" if st["state"] != "warning" else "attention",
            title=f"Spending: {st['state']}", what_happened=st["message"] + " " + " ".join(spend.lines(st)[:2]),
            suggested_change="Open the Spending card on the dashboard. Stop new evaluation fees if the budget is used up.",
            evidence={"spent_cents": st["spent_cents"], "state": st["state"]}))
    elif st["state"] == "no plan" and st["spent_cents"] > 0:
        out.append(dict(
            area="cost", severity="attention", title="Money has been spent but no spending plan is set",
            what_happened=f"Costs so far: ${st['spent_cents'] / 100:,.2f}, with no budget or hard stop date.",
            suggested_change="Set a total budget and a hard stop date in the Spending card.",
            evidence={"spent_cents": st["spent_cents"]}))
    return out


def run_audit(conn, now=None, last_backup_ts=None):
    """Write a note for each finding not already open. Returns the ids of new notes."""
    have = _open_titles(conn)
    ids = []
    for f in find_issues(conn, now=now, last_backup_ts=last_backup_ts):
        if f["title"] in have:
            continue
        ids.append(notes.add_note(conn, source=SRC, now=_ts(now) if now else None, **f))
    return ids
