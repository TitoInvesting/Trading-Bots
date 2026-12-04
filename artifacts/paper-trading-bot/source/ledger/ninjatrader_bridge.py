"""Inbound bars -> local paper simulation only. No external order transport exists."""
import json
import threading
from datetime import datetime, timedelta, timezone

import alerts
import bots
import circuit_breaker as cb
import data_health
import instruments
import ledger_chain as lc
import market_data
import paper_broker as pb
import watchdog

# Serialize cycles in this process. The database transaction also serializes
# timestamp claims across processes; no schema/index changes are required.
_CYCLE_LOCK = threading.RLock()
LIVE_REFUSAL = "NinjaTrader bridge is paper/prop_sim only; live accounts are refused"


def _claim_bar(conn, payload):
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    instrument = payload.get("instrument")
    if not isinstance(instrument, str) or instrument not in instruments.SPECS:
        raise ValueError("unknown instrument")
    bot = payload.get("bot", "pullback")
    if bot not in ("pullback", "trend"):
        raise ValueError("unknown bot (use pullback or trend)")
    account = payload.get("account_id")
    if account is not None and (isinstance(account, bool) or not isinstance(account, int) or account <= 0):
        raise ValueError("account_id must be a positive integer")
    if conn.in_transaction:
        raise ValueError("bridge requires a connection without an open transaction")
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = (conn.execute("SELECT id,mode FROM accounts WHERE id=?", (account,)).fetchone()
               if account is not None else conn.execute(
                   "SELECT id,mode FROM accounts WHERE market='futures' AND mode IN ('paper','prop_sim') "
                   "ORDER BY id LIMIT 1").fetchone())
        if row is None:
            raise LookupError("paper/prop_sim account not found")
        account, mode = row
        if mode not in ("paper", "prop_sim"):
            raise PermissionError(LIVE_REFUSAL)
        raw_ts = payload.get("ts")
        valid_ts = False
        try:
            if not isinstance(raw_ts, str) or "T" not in raw_ts:
                raise ValueError("timestamp must be ISO UTC")
            instant = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
            valid_ts = instant.tzinfo is not None and instant.utcoffset() == timedelta(0)
            stamp = instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if valid_ts else raw_ts
        except (ValueError, TypeError, OverflowError):
            stamp = raw_ts
        history, latest = [], {}
        for (detail,) in conn.execute(
                "SELECT detail FROM log_events WHERE account_id=? AND actor='nt_bridge' AND kind='signal' ORDER BY id",
                (account,)):
            record = json.loads(detail)
            latest[record["instrument"]] = record
            if record["instrument"] == instrument:
                history.append({key: record[key] for key in ("ts", "o", "h", "l", "c")})
        if valid_ts and any(bar["ts"] == stamp for bar in history):
            conn.commit()
            return dict(ok=True, duplicate=True, account_id=account, instrument=instrument, ts=stamp), None
        bar = dict(ts=stamp, **{key: payload.get(key) for key in ("o", "h", "l", "c")})
        health = data_health.check_bars(([history[-1]] if history else []) + [bar])
        issues = list(health["issues"])
        if not valid_ts and not any("timestamp" in issue for issue in issues):
            issues.append("timestamp must be ISO UTC")
        if issues:
            message = "; ".join(issues)
            conn.execute("INSERT INTO log_events (ts,account_id,actor,kind,reasoning,detail) VALUES (?,?,?,?,?,?)",
                         (lc.utc_now(), account, "nt_bridge", "error", message,
                          json.dumps(dict(instrument=instrument, issues=issues))))
            conn.commit()
            raise ValueError(message)
        conn.execute("INSERT INTO log_events (ts,account_id,actor,kind,reasoning,detail) VALUES (?,?,?,?,?,?)",
                     (stamp, account, "nt_bridge", "signal", "validated inbound paper bar",
                      json.dumps(dict(instrument=instrument, **bar), allow_nan=False)))
        conn.commit()
        history.append(bar)
        latest[instrument] = bar
        return dict(ok=True, duplicate=False, account_id=account, instrument=instrument, ts=stamp), (history, latest, bot)
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        raise


def process_bar(conn, payload, *, notes_dir=None, notify=None):
    """Claim a closed UTC bar once, then run existing local risk controls and paper fills."""
    with _CYCLE_LOCK:
        summary, work = _claim_bar(conn, payload)
        if work is None:
            return summary
        history, prices, bot_name = work
        account, instrument, now = summary["account_id"], summary["instrument"], summary["ts"]
        bar = history[-1]
        # Only the new bar can trigger stops; other instruments' last known quotes
        # are used for marks/flattening, never replayed as new stop observations.
        stops = pb.check_stops(conn, account, {instrument: bar}, now)
        open_pnl = pb.open_pnl_cents(conn, account, {inst: quote["c"] for inst, quote in prices.items()})
        checks = [watchdog.check_open_loss(conn, account, open_pnl, now)]
        lucid = watchdog.check_lucid(conn, account, open_pnl, now)
        checks.append(lucid)
        for check in checks:
            if check.get("paused_now"):
                why = check.get("reason") or ", ".join(check.get("reasons") or ["unknown"])
                alerts.raise_alert(conn, source="watchdog", severity="urgent",
                                   title=f"Account {account} paused: {why}", detail=f"open P&L {open_pnl} cents",
                                   dedupe_key=f"watchdog-{account}-{why}", quiet_hours=1, now=now, notify=notify)
        flattens = []
        if lucid.get("flatten_now"):
            why = ", ".join(lucid.get("reasons") or ["lucid_rule"])
            try:
                flattens = pb.flatten_all(conn, account, prices, now, reason=f"lucid flatten: {why}")
            except Exception:
                if conn.in_transaction:
                    conn.rollback()
                flattens = [dict(instrument=instrument, refused=["paper_flatten_failed"])]
            for result in flattens:
                if result.get("refused"):
                    alerts.raise_alert(
                        conn, source="watchdog", severity="urgent",
                        title=f"Account {account} could NOT flatten {result['instrument']}",
                        detail=f"{why}; refused: {result['refused']}",
                        dedupe_key=f"flatten-fail-{account}-{result['instrument']}", quiet_hours=1, now=now, notify=notify)
        if not lucid.get("applies"):
            balance = conn.execute("SELECT COALESCE(SUM(amount_cents),0) FROM entries WHERE account_id=?",
                                   (account,)).fetchone()[0]
            conn.execute("INSERT INTO equity_marks (ts,account_id,open_pnl_cents,balance_cents,equity_cents) "
                         "VALUES (?,?,?,?,?)", (now, account, open_pnl, balance, balance + open_pnl))
            conn.commit()
        flat = not conn.execute("SELECT 1 FROM open_positions WHERE account_id=?", (account,)).fetchone()
        paused = bool(lucid.get("flatten_now") or (flat and (
            cb._latest_instruction(conn, None, ("pause", "resume")) == "pause"
            or cb._latest_instruction(conn, account, ("pause", "resume")) == "pause")))
        summary.update(paused=paused, open_pnl_cents=open_pnl, stops=stops, flattens=flattens,
                       decision=None, order_id=None, reasons=[])
        if paused:
            return summary
        feed = market_data.ReplayFeed({instrument: history})
        feed.pos = feed.length - 1
        kind = bots.PullbackBot if bot_name == "pullback" else bots.TrendBot
        proposal = kind("nt-" + bot_name, instrument).propose(conn, account, feed, notes_dir)
        if proposal is not None:
            result = cb.evaluate(conn, proposal, now=now)
            summary.update(decision=result["decision"], order_id=result["order_id"], reasons=result["reasons"])
            if result["decision"] == "approved":
                summary["fill"] = pb.execute(
                    conn, result["order_id"], pb.fill_price(proposal["side"], bar["c"], instrument, bar=bar), now)
        return summary
