"""Append-only shadow predictions; no bets are sent to a venue.

The existing log_events CHECK excludes 'prediction', so predictions use kind='signal'
with detail.record_type='prediction'. Resolutions use kind='note'. Both are data only.
fee_est is the TOTAL fee for this prediction in dollars, not a per-contract rate.
stake_cents buys stake_cents / (100 * ask) binary contracts at ask dollars each.
At settlement a winning contract pays $1 and a losing contract pays $0. Fractional
contracts are allowed in these shadow calculations; venue rounding is not simulated.
"""
import json
import math
import re
from datetime import date, datetime, timezone


def _now(now=None):
    if now is None:
        return datetime.now(timezone.utc)
    dt = datetime.fromisoformat(now.replace("Z", "+00:00")) if isinstance(now, str) else now
    if not isinstance(dt, datetime) or dt.tzinfo is None:
        raise ValueError("now must be a timezone-aware datetime or ISO timestamp")
    return dt.astimezone(timezone.utc)


def _text(**fields):
    if any(not isinstance(v, str) or not v.strip() for v in fields.values()):
        raise ValueError("all text fields must be non-empty")


def _number(value, name, lower=0, upper=None):
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
            or value < lower or (upper is not None and value > upper)):
        raise ValueError(f"invalid {name}")


def _cents(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be non-negative integer cents")


def _records(conn, actor):
    for row_id, detail in conn.execute(
            "SELECT id, detail FROM log_events WHERE actor=? ORDER BY id", (actor,)):
        yield row_id, json.loads(detail)


def _append(conn, actor, kind, record, now):
    cur = conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning, detail) VALUES (?,?,?,?,?)",
                       (_now(now).strftime("%Y-%m-%dT%H:%M:%SZ"), actor, kind,
                        record["record_type"], json.dumps(record, allow_nan=False)))
    return cur.lastrowid


def set_venue_rules(conn, *, platform, market_type, settlement_source, cutoff_rule, tie_rule,
                    fee_formula, eligibility_note, rules_checked_on, now=None):
    fields = dict(platform=platform, market_type=market_type, settlement_source=settlement_source,
                  cutoff_rule=cutoff_rule, tie_rule=tie_rule, fee_formula=fee_formula,
                  eligibility_note=eligibility_note, rules_checked_on=rules_checked_on)
    _text(**fields)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", rules_checked_on):
        raise ValueError("rules_checked_on must be YYYY-MM-DD")
    date.fromisoformat(rules_checked_on)
    with conn:
        return _append(conn, "venue_rules", "config_change",
                       dict(record_type="venue_rules", **fields), now)


def get_venue_rules(conn, platform, market_type):
    latest = None
    for _, record in _records(conn, "venue_rules"):
        if record.get("platform") == platform and record.get("market_type") == market_type:
            latest = record
    return latest


def rules_status(conn, platform, market_type, now=None, stale_days=30):
    rules = get_venue_rules(conn, platform, market_type)
    if rules is None:
        return "missing"
    age = (_now(now).date() - date.fromisoformat(rules["rules_checked_on"])).days
    return "ok" if 0 <= age <= stale_days else "stale"


def log_prediction(conn, *, event_id, student, platform, market_type, outcome_label, prob,
                   market_ask, fee_est=0.0, action="bet", stake_cents=0,
                   max_event_stake_cents=None, reasoning="", now=None):
    _text(event_id=event_id, student=student, platform=platform,
          market_type=market_type, outcome_label=outcome_label)
    # An insufficient-data pass has no forecast. Do not manufacture a 50% prediction
    # or pollute Brier scorecards with a placeholder solely to satisfy a JSON field.
    if prob is not None or action != "pass":
        _number(prob, "prob", upper=1)
    _number(market_ask, "market_ask", upper=1)
    _number(fee_est, "fee_est")
    _cents(stake_cents, "stake_cents")
    if action not in ("bet", "pass"):
        raise ValueError("action must be bet or pass")
    if action == "bet" and market_ask == 0:
        raise ValueError("a paper bet requires a positive ask")
    if action == "pass" and (stake_cents or fee_est):
        raise ValueError("a pass cannot commit stake or fees")
    if max_event_stake_cents is not None:
        _cents(max_event_stake_cents, "max_event_stake_cents")
    if conn.in_transaction:
        raise RuntimeError("log_prediction requires a connection without an open transaction")
    # Serialize the cap check and insert across SQLite connections, not just within this process.
    conn.execute("BEGIN IMMEDIATE")
    try:
        if action == "bet" and rules_status(conn, platform, market_type, now=now) != "ok":
            raise ValueError("venue rules missing or stale; owner must enter/check rules first")
        total = 0
        for _, rec in _records(conn, "predictions"):
            if rec.get("event_id") != event_id:
                continue
            if rec.get("record_type") == "resolution" and rec.get("platform") == platform:
                raise ValueError("cannot predict an already resolved event on this platform")
            if rec.get("record_type") == "prediction" and rec.get("action") == "bet":
                total += rec["stake_cents"]
        if action == "bet" and max_event_stake_cents is not None and total + stake_cents > max_event_stake_cents:
            raise ValueError("combined event stake exceeds the cross-platform cap")
        result = _append(conn, "predictions", "signal",
                         dict(record_type="prediction", event_id=event_id, student=student,
                              platform=platform, market_type=market_type, outcome_label=outcome_label,
                              prob=prob, market_ask=market_ask, fee_est=fee_est, action=action,
                              stake_cents=stake_cents, reasoning=reasoning), now)
        conn.commit()
        return result
    except Exception:
        conn.rollback()
        raise


def resolve_event(conn, *, event_id, platform, winning_outcome, official_value=None, now=None):
    _text(event_id=event_id, platform=platform, winning_outcome=winning_outcome)
    with conn:
        return _append(conn, "predictions", "note",
                       dict(record_type="resolution", event_id=event_id, platform=platform,
                            winning_outcome=winning_outcome, official_value=official_value), now)


def list_predictions(conn, *, student=None, action=None):
    """Read forecasts newest-first, with the latest append-only resolution and current rules."""
    if action not in (None, "", "bet", "pass"):
        raise ValueError("action must be bet or pass")
    records = [(row_id, ts, json.loads(detail)) for row_id, ts, detail in conn.execute(
        "SELECT id, ts, detail FROM log_events WHERE actor='predictions' ORDER BY id DESC")]
    resolutions, statuses, result = {}, {}, []
    for _, _, record in records:
        if record.get("record_type") == "resolution":
            resolutions.setdefault((record["event_id"], record["platform"]), record)
    for row_id, ts, record in records:
        if record.get("record_type") != "prediction":
            continue
        if (student and record["student"] != student) or (action and record["action"] != action):
            continue
        key = (record["platform"], record["market_type"])
        if key not in statuses:
            statuses[key] = rules_status(conn, *key)
        resolved = resolutions.get((record["event_id"], record["platform"]))
        status = ("Won" if record["outcome_label"] == resolved["winning_outcome"] else "Lost") if resolved else "Pending"
        edge = None if record["prob"] is None else record["prob"] - (record["market_ask"] + record["fee_est"])
        result.append(dict(record, id=row_id, ts=ts, status=status, rule_status=statuses[key], net_edge=edge))
    return sorted(result, key=lambda r: (r["ts"], r["id"]), reverse=True)


def calibration_stats(conn, student=None):
    records = list(_records(conn, "predictions"))
    # Later append-only resolution records supersede earlier ones for the same venue/event.
    resolutions = {(r["event_id"], r["platform"]): r for _, r in records
                   if r.get("record_type") == "resolution"}
    events, squared, platforms = set(), [], {}
    for _, r in records:
        if r.get("record_type") != "prediction" or (student is not None and r["student"] != student):
            continue
        resolved = resolutions.get((r["event_id"], r["platform"]))
        if resolved is None or r["prob"] is None:
            continue
        y = int(r["outcome_label"] == resolved["winning_outcome"])
        squared.append((r["prob"] - y) ** 2)
        events.add(r["event_id"])
        pnl = 0.0
        if r["action"] == "bet":
            stake, ask = r["stake_cents"], r["market_ask"]
            pnl = (stake * (1 - ask) / ask if y else -stake) - r["fee_est"] * 100
        p = platforms.setdefault(r["platform"], dict(n_predictions=0, paper_pnl_cents=0.0))
        p["n_predictions"] += 1
        p["paper_pnl_cents"] += pnl
    return dict(n_predictions=len(squared), n_independent_events=len(events),
                brier_score=sum(squared) / len(squared) if squared else None,
                per_platform=platforms,
                verdict="insufficient data" if len(events) < 30 else "review required; not proof of edge")
