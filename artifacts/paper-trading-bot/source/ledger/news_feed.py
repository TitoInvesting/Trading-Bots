"""News calendar feed for the Lucid news rule (2026-11-14).

Reads a public weekly economic calendar and loads USD high-impact events into the ledger with
lucid_rules.load_news_events. Default source: the Forex Factory weekly JSON that the faireconomy mirror
publishes (unofficial, free, no key). NOT verified live from this workspace (the sandbox cannot reach it):
the field names (title, country, date, impact) come from how that feed is commonly described, so the first
run on the real host must be checked by eye. Run refresh_calendar every few hours. If a fetch fails nothing
is loaded and the breaker's own staleness rule refuses new Lucid risk once the last load is 24 hours old.
A feed can be wrong or late: for the day's key events (CPI, jobs, FOMC) compare with the BLS and Fed
calendars. Manual entry (lucid_rules.load_news_events) always works as a backup.
"""
import json
import urllib.request
from datetime import datetime, timezone, timedelta

import lucid_rules as lr
import alerts

SOURCES = ("https://nfs.faireconomy.media/ff_calendar_thisweek.json",
           "https://nfs.faireconomy.media/ff_calendar_nextweek.json")


def parse_events(payload):
    """payload: list of dicts. Returns [{ts_utc, name, currency, impact}] for the rows that parse."""
    out = []
    for row in payload:
        try:
            dt = datetime.fromisoformat(str(row["date"]).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                continue                              # a time without a zone is unsafe: skip it
            out.append({"ts_utc": dt.astimezone(timezone.utc).strftime(lr.FMT), "name": str(row["title"]),
                        "currency": str(row["country"]).upper(), "impact": str(row["impact"]).lower()})
        except (KeyError, ValueError, TypeError):
            continue
    return out


def _http_get(url, timeout=15):
    with urllib.request.urlopen(url, timeout=timeout) as resp:      # nosec - fixed public URLs
        return json.loads(resp.read().decode("utf-8"))


def refresh_calendar(conn, now=None, fetch=_http_get, urls=SOURCES, notify=None):
    """Fetch, parse, load. Returns {"ok", "events", "covered_to", "error"}. Never raises."""
    now = now or lr._now()
    events, ok_urls, err = [], 0, None
    for i, url in enumerate(urls):
        try:
            payload = fetch(url)
            if not isinstance(payload, list):
                raise ValueError("unexpected calendar shape")
            events += parse_events(payload)
            ok_urls += 1
        except Exception as exc:                  # a failed fetch must not crash the service
            err = repr(exc)
            if i == 0:
                break                              # no current week: do not claim any coverage
    if ok_urls == 0:
        conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning, detail) VALUES (?,?,?,?,?)",
                     (now, "news_feed", "error", "news calendar fetch failed", json.dumps({"error": err})))
        conn.commit()
        alerts.raise_alert(conn, source="news_feed", severity="urgent", dedupe_key="news_feed_failed",
                           title="News calendar could not be loaded. New Lucid trades stop once it is 24 hours old.",
                           detail=err, now=now, notify=notify)
        return {"ok": False, "events": 0, "covered_to": None, "error": err}
    start = lr._parse(now) - timedelta(days=1)
    # The weekly feeds run Sunday to Saturday (New York dates). Coverage ends where the fetched weeks end,
    # so late in the week one fetch covers little and the breaker's staleness rule takes over.
    et = lr._parse(now).astimezone(lr.NY)
    week_start = et.date() - timedelta(days=(et.weekday() + 1) % 7)
    end_day = week_start + timedelta(days=7 * ok_urls)
    covered_to = datetime(end_day.year, end_day.month, end_day.day, tzinfo=lr.NY).astimezone(timezone.utc)
    n = lr.load_news_events(conn, events, source="faireconomy-ff-weekly", range_from=lr._fmt(start),
                            range_to=lr._fmt(covered_to), now=now)
    return {"ok": True, "events": n, "covered_to": lr._fmt(covered_to), "error": err}
