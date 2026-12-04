"""GET-only market data. No external execution API is implemented or reachable.

Alpaca bars still forming are excluded; OANDA candles must explicitly be complete.
Provider credentials are headers, never URLs, logs, exceptions or ledger records.
"""
import calendar
import copy
import json
import math
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

import data_health
import expansion_markets

FOREX_PAIRS = ("EUR_USD", "GBP_USD", "AUD_USD", "USD_CAD", "USD_CHF", "USD_JPY")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("Market-data redirects are refused")


def _names(values):
    if isinstance(values, str):
        values = values.split(",")
    values = list(values)
    if not values or any(not isinstance(v, str) or not v.strip() for v in values):
        raise ValueError("at least one instrument is required")
    return list(dict.fromkeys(v.strip().upper() for v in values))


def _integer(value, name, maximum):
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        raise ValueError(f"{name} must be an integer between 1 and {maximum}")


def _timestamp(value):
    if not isinstance(value, str):
        raise ValueError("invalid provider timestamp")
    instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.tzinfo is None:
        raise ValueError("provider timestamp needs a timezone")
    return instant.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json(url, headers, opener, timeout, provider):
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be positive and finite")
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        open_fn = opener or urllib.request.build_opener(_NoRedirect()).open
        with open_fn(request, timeout=timeout) as response:
            payload = response.read(5_000_001)
            if len(payload) > 5_000_000:
                raise ValueError("oversized response")
            return json.loads(payload)
    except urllib.error.HTTPError as error:
        code = error.code
        error.close()
        raise RuntimeError(f"{provider} market-data HTTP {code}") from None
    except Exception:
        raise RuntimeError(f"{provider} market-data request failed or returned invalid JSON") from None


def _validated(bars, provider):
    bars.sort(key=lambda b: b["ts"])
    result = data_health.check_bars(bars)
    if not result["ok"]:
        raise ValueError(f"{provider} bars failed health checks: " + "; ".join(result["issues"]))
    return bars


def _bar(row, *, oanda=False):
    prices = row["mid"] if oanda else row
    values = {}
    for field in ("o", "h", "l", "c"):
        if isinstance(prices[field], bool):
            raise ValueError("boolean price is invalid")
        values[field] = float(prices[field])
    return dict(ts=_timestamp(row["time"] if oanda else row["t"]), **values)


def _bar_end(start, number, unit):
    instant = datetime.fromisoformat(start.replace("Z", "+00:00"))
    if unit == "Month":
        index = instant.year * 12 + instant.month - 1 + number
        year, month = divmod(index, 12)
        return instant.replace(year=year, month=month + 1,
                               day=min(instant.day, calendar.monthrange(year, month + 1)[1]))
    return instant + timedelta(seconds=number * {"Min": 60, "Hour": 3600, "Day": 86400, "Week": 604800}[unit])


def fetch_alpaca_crypto_bars(symbols, *, timeframe="1Hour", limit=100,
                             api_key=None, secret_key=None, opener=None, timeout=15):
    names = _names(symbols)
    canonical = []
    for name in names:
        base = name.removesuffix("/USD")
        if base not in expansion_markets.ALLOWED_CRYPTO or name not in (base, base + "/USD"):
            raise ValueError("crypto symbol is not allowed")
        if base + "/USD" not in canonical:
            canonical.append(base + "/USD")
    match = re.fullmatch(r"([1-9]\d?)(Min|Hour|Day|Week|Month)", timeframe) if isinstance(timeframe, str) else None
    if not match:
        raise ValueError("unsupported Alpaca timeframe")
    number, unit = int(match[1]), match[2]
    _integer(limit, "limit", 10000)
    key = api_key or os.environ.get("ALPACA_CRYPTO_API_KEY")
    secret = secret_key or os.environ.get("ALPACA_CRYPTO_SECRET_KEY")
    if not key or not secret:
        raise RuntimeError("Alpaca Crypto data credentials are not configured")
    result = {}
    now = datetime.now(timezone.utc)
    lookback_days = max(limit * 2, 30) if unit in ("Day", "Week", "Month") else 14
    start = (now - timedelta(days=lookback_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for symbol in canonical:
        query = urllib.parse.urlencode(dict(symbols=symbol, timeframe=timeframe, limit=limit,
                                           start=start, sort="desc"))
        payload = _read_json("https://data.alpaca.markets/v1beta3/crypto/us/bars?" + query,
                             {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret},
                             opener, timeout, "Alpaca")
        try:
            bars = [_bar(row) for row in payload["bars"][symbol]]
            bars = [b for b in bars if _bar_end(b["ts"], number, unit) <= now]
        except (KeyError, TypeError, ValueError, OverflowError):
            raise ValueError("Alpaca returned malformed OHLC bars") from None
        result[symbol] = _validated(bars, "Alpaca")
    return result


def fetch_oanda_forex_bars(pairs, *, granularity="H1", count=100, api_key=None, opener=None, timeout=15):
    names = _names(pairs)
    if any(pair not in FOREX_PAIRS for pair in names):
        raise ValueError("forex pair is not allowed")
    if granularity not in ("S5", "S10", "S15", "S30", "M1", "M2", "M4", "M5", "M10", "M15",
                            "M30", "H1", "H2", "H3", "H4", "H6", "H8", "H12", "D", "W", "M"):
        raise ValueError("unsupported OANDA granularity")
    _integer(count, "count", 5000)
    key = api_key or os.environ.get("OANDA_FOREX_PAPER_API_KEY")
    if not key:
        raise RuntimeError("OANDA Practice data credential is not configured")
    result = {}
    for pair in names:
        query = urllib.parse.urlencode(dict(granularity=granularity, count=count, price="M"))
        payload = _read_json(f"https://api-fxpractice.oanda.com/v3/instruments/{pair}/candles?" + query,
                             {"Authorization": "Bearer " + key}, opener, timeout, "OANDA Practice")
        try:
            bars = [_bar(row, oanda=True) for row in payload["candles"] if row.get("complete") is True]
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            raise ValueError("OANDA Practice returned malformed OHLC candles") from None
        result[pair] = _validated(bars, "OANDA Practice")
    return result


class LivePollingFeed:
    """Atomic refresh: a bad instrument cannot advance any part of the feed.

    fetch_fn supplies closed bars; both provider adapters enforce closure before
    returning them. Explicit complete=False metadata is also refused here.
    """
    def __init__(self, instruments, fetch_fn, *, conn=None, notify=None):
        self._instruments = _names(instruments)
        self.fetch_fn, self.conn, self.notify = fetch_fn, conn, notify
        self._bars = {inst: [] for inst in self._instruments}

    def instruments(self):
        return list(self._instruments)

    def history(self, inst):
        return copy.deepcopy(self._bars[inst])

    def last(self, inst):
        bars = self._bars[inst]
        return dict(bars[-1]) if bars else None

    def now_ts(self):
        return max((bars[-1]["ts"] for bars in self._bars.values() if bars), default=None)

    def advance(self):
        try:
            fetched = self.fetch_fn()
        except Exception:
            fetched = {}
        healthy, changed = True, False
        candidate = {}
        for inst in self._instruments:
            bars = fetched.get(inst, []) if isinstance(fetched, dict) else []
            try:
                bars = [dict(b, ts=_timestamp(b["ts"])) for b in bars]
            except (KeyError, TypeError, ValueError, OverflowError):
                bars = []
            if isinstance(bars, list) and any(isinstance(b, dict) and b.get("complete") is False for b in bars):
                bars = []  # never retain an explicitly unclosed candle
            if self.conn is not None:
                result = data_health.guard_and_alert(self.conn, inst, bars, notify=self.notify)
            else:
                result = data_health.check_bars(bars)
            if not result["ok"]:
                healthy = False
                continue
            try:
                # Canonical timestamps allow consistent comparisons across offsets.
                normalized = bars
                previous = self._bars[inst]
                if previous and normalized[-1]["ts"] < previous[-1]["ts"]:
                    healthy = False
                    continue
                newer = not previous or normalized[-1]["ts"] > previous[-1]["ts"]
                changed = changed or newer
                candidate[inst] = copy.deepcopy(normalized if newer else previous)
            except (TypeError, ValueError, OverflowError):
                healthy = False
        if healthy and changed:
            self._bars = candidate
            return True
        return False
