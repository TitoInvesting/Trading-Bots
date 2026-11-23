"""Official calendar sources for the Lucid news rule (2026-11-17).

Adds the BLS release calendar (bls.ics: CPI, jobs report, PPI) and FOMC decision days to news_events, and
cross-checks them against the unofficial weekly feed (news_feed.py). These are EXTRA events: they are loaded
with counts_as_coverage=False, so they never make the calendar look complete. Staleness still depends on the
full weekly feed; if that fails, new Lucid risk still stops after 24 hours.

NOT verified live (the workspace cannot reach bls.gov): the .ics layout is parsed defensively (folded lines,
UTC, TZID and, for BLS only, zone-less times read as Eastern because the BLS page says all times are Eastern).
Anything it cannot parse is skipped, never guessed. First run on the real host: look at the loaded events by eye.
The BLS page showed at least one odd date, so every date is a claim to check, not a fact.
FOMC dates are typed in by hand from the Fed's calendar page (decision day, 2:00 pm Eastern); the Fed page
format is not parsed. Whether BLS allows automated fetching is not stated on its schedule page: check its notices.
"""
import json
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import alerts
import lucid_rules as lr

NY = ZoneInfo("America/New_York")
BLS_ICS = "https://www.bls.gov/schedule/news_release/bls.ics"
# Names kept from the BLS calendar (lowercase substrings). Edit here to widen or narrow the list.
KEEP = ("employment situation", "consumer price index", "producer price index")
SRC_BLS, SRC_FED = "official-bls-ics", "official-fomc-manual"


def _unfold(text):
    out = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line[:1] in (" ", "\t") and out:
            out[-1] += line[1:]
        else:
            out.append(line)
    return out


def parse_ics(text, assume_tz=NY):
    """Return [{ts_utc, name, currency, impact}] for events whose name matches KEEP."""
    events, cur = [], None
    for line in _unfold(text):
        if line.startswith("BEGIN:VEVENT"):
            cur = {}
        elif line.startswith("END:VEVENT"):
            if cur and "start" in cur and "summary" in cur:
                name = cur["summary"]
                if any(k in name.lower() for k in KEEP):
                    events.append({"ts_utc": cur["start"], "name": name, "currency": "USD", "impact": "high"})
            cur = None
        elif cur is not None and ":" in line:
            key, _, val = line.partition(":")
            base = key.split(";")[0].upper()
            if base == "SUMMARY":
                cur["summary"] = val.strip()
            elif base == "DTSTART":
                dt = _parse_dt(key, val.strip(), assume_tz)
                if dt is not None:
                    cur["start"] = dt.astimezone(timezone.utc).strftime(lr.FMT)
    return events


def _parse_dt(key, val, assume_tz):
    try:
        if "VALUE=DATE" in key.upper() and "T" not in val:
            return None                                    # all-day: no time of day, so unusable
        if val.endswith("Z"):
            return datetime.strptime(val, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        naive = datetime.strptime(val, "%Y%m%dT%H%M%S")
        tz = assume_tz
        for part in key.split(";")[1:]:
            if part.upper().startswith("TZID="):
                tz = ZoneInfo(part[5:])
        return naive.replace(tzinfo=tz) if tz else None
    except Exception:
        return None


def fomc_events(decision_dates):
    """decision_dates: ['2026-12-09', ...] = the SECOND day of each meeting, typed from the Fed's calendar."""
    out = []
    for d in decision_dates:
        dt = datetime.strptime(d.strip(), "%Y-%m-%d").replace(hour=14, tzinfo=NY)
        out.append({"ts_utc": dt.astimezone(timezone.utc).strftime(lr.FMT), "name": "FOMC rate decision",
                    "currency": "USD", "impact": "high"})
    return out


def _new_only(conn, events, source):
    return [e for e in events if not conn.execute(
        "SELECT 1 FROM news_events WHERE ts_utc = ? AND name = ? AND source = ?",
        (e["ts_utc"], e["name"], source)).fetchone()]


def load_official(conn, bls_text=None, fomc_dates=(), now=None):
    now = now or lr._now()
    n = 0
    start, end = now, lr._fmt(lr._parse(now) + timedelta(days=370))
    if bls_text:
        ev = _new_only(conn, parse_ics(bls_text), SRC_BLS)
        n += lr.load_news_events(conn, ev, source=SRC_BLS, range_from=start, range_to=end, now=now,
                                 counts_as_coverage=False)
    if fomc_dates:
        ev = _new_only(conn, fomc_events(fomc_dates), SRC_FED)
        n += lr.load_news_events(conn, ev, source=SRC_FED, range_from=start, range_to=end, now=now,
                                 counts_as_coverage=False)
    conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning, detail) VALUES (?,?,?,?,?)",
                 (now, "official_calendar", "note", "official calendar loaded", json.dumps({"new_events": n})))
    conn.commit()
    return n


MIRROR_NAMES = ("cpi", "consumer price", "non-farm", "nonfarm", "employment situation", "fomc", "federal funds rate",
                "ppi", "producer price")


def cross_check(conn, now=None, days=14, tolerance_min=60, notify=None):
    """Raise an 'attention' alert for each disagreement between the official dates and the weekly feed.
    Only looks where the weekly feed says it has coverage. Returns the list of disagreements."""
    now = now or lr._now()
    lo, hi = now, lr._fmt(lr._parse(now) + timedelta(days=days))
    cov = conn.execute("SELECT range_from, range_to FROM news_calendar_loads WHERE source NOT LIKE 'official-%' "
                       "ORDER BY id DESC LIMIT 1").fetchone()
    if cov is None:
        return []
    hi = min(hi, cov[1])
    tol = timedelta(minutes=tolerance_min)

    def near(ts, rows):
        return any(abs(lr._parse(ts) - lr._parse(r)) <= tol for (r,) in rows)

    mirror = conn.execute("SELECT ts_utc, name FROM news_events WHERE source NOT LIKE 'official-%' "
                          "AND ts_utc BETWEEN ? AND ?", (lo, hi)).fetchall()
    official = conn.execute("SELECT ts_utc, name FROM news_events WHERE source LIKE 'official-%' "
                            "AND ts_utc BETWEEN ? AND ?", (lo, hi)).fetchall()
    issues = []
    for ts, name in official:
        if not near(ts, [(m[0],) for m in mirror]):
            issues.append(f"Official calendar has '{name}' at {ts}, the weekly feed does not")
    for ts, name in mirror:
        if any(k in name.lower() for k in MIRROR_NAMES) and not near(ts, [(o[0],) for o in official]):
            issues.append(f"Weekly feed has '{name}' at {ts}, the official calendar does not")
    for msg in dict.fromkeys(issues):
        alerts.raise_alert(conn, source="official_calendar", severity="attention", title="Calendar sources disagree",
                           detail=msg, dedupe_key="cal-" + msg[:80], quiet_hours=24, now=now, notify=notify)
    return issues


def fetch_text(url=BLS_ICS, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "trading-bots-calendar/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:                      # nosec - fixed public URL
        return r.read().decode("utf-8", "replace")
