"""Standard-library checks for OHLC data. Missing zero-volume bars need not be gaps."""
import math
from datetime import datetime, timedelta, timezone

import alerts
import json


def _utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if (not isinstance(value, datetime) or value.tzinfo is None
            or value.utcoffset() != timedelta(0)):
        raise ValueError("timestamp must be ISO UTC")
    return value


def check_bars(bars, *, max_jump_pct=15.0, max_gap_minutes=None, stale_after_seconds=None, now=None):
    for name, value in (("max_jump_pct", max_jump_pct), ("max_gap_minutes", max_gap_minutes),
                        ("stale_after_seconds", stale_after_seconds)):
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                  or not math.isfinite(value) or value < 0):
            raise ValueError(f"{name} must be a finite non-negative number")
    issues = []
    if not isinstance(bars, list) or not bars:
        return dict(ok=False, issues=["bars must be a non-empty list"])
    previous_ts = previous_close = last_ts = None
    for i, bar in enumerate(bars):
        if not isinstance(bar, dict):
            issues.append(f"bar {i}: expected an OHLC record")
            continue
        try:
            ts = _utc(bar["ts"])
            if previous_ts is not None:
                delta = (ts - previous_ts).total_seconds()
                if delta <= 0:
                    issues.append(f"bar {i}: timestamps are not strictly increasing")
                elif max_gap_minutes is not None and delta > max_gap_minutes * 60:
                    issues.append(f"bar {i}: timestamp gap exceeds max_gap_minutes")
            previous_ts = last_ts = ts
        except (KeyError, TypeError, ValueError, OverflowError):
            issues.append(f"bar {i}: invalid ISO UTC timestamp")
        try:
            o, h, l, c = (bar[k] for k in ("o", "h", "l", "c"))
            if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0
                   for v in (o, h, l, c)):
                raise ValueError("non-positive or non-finite price")
            if not l <= min(o, c) <= max(o, c) <= h:
                issues.append(f"bar {i}: invalid OHLC ordering")
            if previous_close is not None and abs(c - previous_close) / previous_close * 100 > max_jump_pct:
                issues.append(f"bar {i}: close jump exceeds max_jump_pct")
            previous_close = c
        except (KeyError, TypeError, ValueError, OverflowError):
            issues.append(f"bar {i}: prices must be positive finite numbers")
    if stale_after_seconds is not None and last_ts is not None:
        current = _utc(now) if now is not None else datetime.now(timezone.utc)
        if (current - last_ts).total_seconds() > stale_after_seconds:
            issues.append("latest bar is stale")
        elif last_ts > current:
            issues.append("latest bar is in the future")
    return dict(ok=not issues, issues=issues)


def guard_and_alert(conn, instrument, bars, *, now=None, notify=None, **kw):
    result = check_bars(bars, now=now, **kw)
    if not result["ok"]:
        ts = (_utc(now) if now is not None else datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning, detail) VALUES (?,?,?,?,?)",
                     (ts, "data-health", "error", f"{instrument}: invalid market bars",
                      json.dumps(dict(instrument=instrument, issues=result["issues"]))))
        conn.commit()
        alerts.raise_alert(conn, source="data-health", severity="urgent",
                           title=f"{instrument}: market data failed health checks",
                           detail="; ".join(result["issues"]), dedupe_key=f"data-health-{instrument}",
                           quiet_hours=1, now=ts, notify=notify)
    return result
