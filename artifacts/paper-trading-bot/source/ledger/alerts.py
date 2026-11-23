"""Alerts (2026-11-14). raise_alert writes a row unless the same dedupe_key was already raised in the last
`quiet_hours`, so a feed that fails every 5 minutes makes one alert, not 288. Sending it to the phone is
not built yet: pass `notify=callable(row_dict)` when the service exists. Secrets are scrubbed first."""
from datetime import datetime, timedelta, timezone

import improvement_notes as imp

FMT = "%Y-%m-%dT%H:%M:%SZ"


def raise_alert(conn, *, source, severity, title, detail=None, dedupe_key=None, quiet_hours=6, now=None, notify=None):
    now = now or datetime.now(timezone.utc).strftime(FMT)
    key = dedupe_key or f"{source}:{title}"
    since = (datetime.strptime(now, FMT) - timedelta(hours=quiet_hours)).strftime(FMT)
    if conn.execute("SELECT 1 FROM alerts WHERE dedupe_key = ? AND ts >= ?", (key, since)).fetchone():
        return None
    title, detail = imp.scrub(title), imp.scrub(detail) if detail else None
    cur = conn.execute("INSERT INTO alerts (ts, source, severity, title, detail, dedupe_key) VALUES (?,?,?,?,?,?)",
                       (now, source, severity, title, detail, key))
    conn.commit()
    row = {"id": cur.lastrowid, "ts": now, "source": source, "severity": severity, "title": title, "detail": detail}
    if notify:
        try:
            notify(row)
        except Exception:
            pass                                    # a failed phone push must never stop the bots
    return row
