"""Price feeds (2026-11-16). One interface, so the runner never knows where bars come from.

ReplayFeed steps through stored bars one bar per advance(): used for tests, replay and paper runs.
There is NO live feed yet: LiveFeed is a stub. Pick the data source with the chosen broker/platform,
then implement LiveFeed.advance() to return True when a new closed bar arrived.
A bar is a dict: ts (ISO UTC 'YYYY-MM-DDTHH:MM:SSZ'), o, h, l, c.
"""
import csv
import random
from datetime import datetime, timedelta


class ReplayFeed:
    def __init__(self, bars_by_instrument):
        lengths = {len(v) for v in bars_by_instrument.values()}
        if len(lengths) != 1:
            raise ValueError("every instrument needs the same number of bars")
        self.bars = bars_by_instrument
        self.pos = -1
        self.length = lengths.pop()

    def advance(self):
        if self.pos + 1 >= self.length:
            return False
        self.pos += 1
        return True

    def instruments(self):
        return list(self.bars)

    def history(self, instrument):
        return self.bars[instrument][: self.pos + 1]

    def last(self, instrument):
        return self.bars[instrument][self.pos] if self.pos >= 0 else None

    def now_ts(self):
        if self.pos < 0:
            return None
        return next(iter(self.bars.values()))[self.pos]["ts"]


class LiveFeed:
    def __init__(self, *a, **k):
        raise NotImplementedError("no live data source chosen yet; see market_data.py")


def load_csv(path):
    """CSV columns: instrument,ts,o,h,l,c (one row per bar)."""
    out = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            out.setdefault(row["instrument"], []).append(
                dict(ts=row["ts"], o=float(row["o"]), h=float(row["h"]), l=float(row["l"]), c=float(row["c"])))
    return out


def load_firstrate(path, instrument, tz="America/New_York"):
    """FirstRate Data bar file (txt/csv, optionally inside a .zip).
    Columns assumed: datetime,open,high,low,close[,volume]; header optional.
    Timestamps are ASSUMED to be US Eastern (verify on the free sample) and are converted to UTC.
    Returns {instrument: [bars]} like load_csv. Bad rows are skipped and counted in the second return value."""
    import io, zipfile
    from zoneinfo import ZoneInfo
    if str(path).lower().endswith(".zip"):
        z = zipfile.ZipFile(path)
        name = [n for n in z.namelist() if not n.endswith("/")][0]
        text = io.TextIOWrapper(z.open(name), encoding="utf-8", newline="")
    else:
        text = open(path, newline="", encoding="utf-8")
    et, utc = ZoneInfo(tz), ZoneInfo("UTC")
    bars, bad = [], 0
    with text:
        for row in csv.reader(text):
            if len(row) < 5:
                bad += 1
                continue
            try:
                raw = row[0].strip()
                fmt = "%Y-%m-%d %H:%M:%S" if len(raw) > 10 else "%Y-%m-%d"
                t = datetime.strptime(raw, fmt).replace(tzinfo=et).astimezone(utc)
                o, h, l, c = (float(x) for x in row[1:5])
            except ValueError:
                bad += 1  # header line or garbage
                continue
            bars.append(dict(ts=t.strftime("%Y-%m-%dT%H:%M:%SZ"), o=o, h=h, l=l, c=c))
    bars.sort(key=lambda b: b["ts"])
    return {instrument: bars}, bad


def synthetic_bars(n, start_price=20000.0, drift=0.0, vol=0.002, seed=1, start="2026-11-02T14:30:00Z", step_minutes=5):
    """SYNTHETIC random-walk bars for tests and demos only. Not market data; never use for conclusions."""
    rng = random.Random(seed)
    t = datetime.strptime(start, "%Y-%m-%dT%H:%M:%SZ")
    price, bars = start_price, []
    for _ in range(n):
        o = price
        c = o * (1 + drift + rng.gauss(0, vol))
        h = max(o, c) * (1 + abs(rng.gauss(0, vol / 3)))
        l = min(o, c) * (1 - abs(rng.gauss(0, vol / 3)))
        bars.append(dict(ts=t.strftime("%Y-%m-%dT%H:%M:%SZ"), o=round(o, 2), h=round(h, 2), l=round(l, 2), c=round(c, 2)))
        price, t = c, t + timedelta(minutes=step_minutes)
    return bars
