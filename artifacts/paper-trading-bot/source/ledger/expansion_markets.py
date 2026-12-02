"""Advisory expansion guards for PAPER research only, not exchange calendars or orders.

Windows implement the requested ET liquidity rules, not holiday schedules or a
claim that an exchange is open. Crypto/forex remain deferred; passing a helper
does not configure an instrument, approve leverage, or authorize execution.
Spread cents describe a whole spread contract (including its multiplier).
"""
import json
import math
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import improvement_notes

ET = ZoneInfo("America/New_York")
CASH_SETTLED = {"XSP"}
ALLOWED_CRYPTO = {"BTC", "ETH", "DOGE", "SOL"}


def _utc(value=None):
    if value is None:
        return datetime.now(timezone.utc)
    dt = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    if not isinstance(dt, datetime) or dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return dt.astimezone(timezone.utc)


def _stamp(value=None):
    return _utc(value).strftime("%Y-%m-%dT%H:%M:%SZ")


def _number(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _integer(value, minimum=None):
    return (not isinstance(value, bool) and isinstance(value, int)
            and (minimum is None or value >= minimum))


def _window(ts_utc, start_hour):
    if ts_utc is None:
        return False
    try:
        local = _utc(ts_utc).astimezone(ET)
    except (TypeError, ValueError, OverflowError):
        return False
    return local.weekday() < 5 and 4 <= local.hour < start_hour


def in_stock_window(ts_utc):
    return _window(ts_utc, 21)


def screen_dividend(*, yield_pct, payout_ratio_pct, years_paid, min_yield=1.5,
                    max_yield=10.0, max_payout_ratio=75.0, min_years=5):
    reasons = []
    if (not all(_number(x) for x in (min_yield, max_yield, max_payout_ratio))
            or min_yield < 0 or max_yield < min_yield or max_payout_ratio < 0
            or not _integer(min_years, 0)):
        return dict(ok=False, reasons=["invalid_dividend_screen_configuration"])
    if not _number(yield_pct) or yield_pct < 0:
        reasons.append("invalid_yield")
    elif yield_pct < min_yield:
        reasons.append("yield_below_minimum")
    elif yield_pct > max_yield:
        reasons.append("yield_trap")
    if not _number(payout_ratio_pct) or payout_ratio_pct < 0 or payout_ratio_pct > max_payout_ratio:
        reasons.append("unsustainable_payout_ratio")
    if not _integer(years_paid, 0):
        reasons.append("invalid_payout_history")
    elif years_paid < min_years:
        reasons.append("short_payout_history")
    return dict(ok=not reasons, reasons=reasons)


class StocksGuard:
    def __init__(self, sector=None, tickers=()):
        self.sector = sector
        self.tickers = tuple(tickers) if tickers is not None and not isinstance(tickers, str) else ()

    def check_entry(self, ticker, ts_utc):
        reasons = []
        if not isinstance(self.sector, str) or not self.sector.strip():
            reasons.append("sector_unconfigured")
        if not self.tickers:
            reasons.append("tickers_unconfigured")
        if not isinstance(ticker, str) or not ticker.strip() or ticker not in self.tickers:
            reasons.append("ticker_not_confirmed")
        if not in_stock_window(ts_utc):
            reasons.append("outside_stock_window")
        return dict(ok=not reasons, reasons=reasons)


def log_sec_filing(conn, *, ticker, form_type, filed_ts, event_date=None, summary="", now=None):
    if not isinstance(ticker, str) or not re.fullmatch(r"[A-Za-z0-9.^-]{1,20}", ticker):
        raise ValueError("invalid ticker")
    form = form_type.upper().removeprefix("FORM ").strip() if isinstance(form_type, str) else ""
    if form not in ("4", "13D", "8-K", "10-Q", "10-K"):
        raise ValueError("unsupported SEC form")
    if filed_ts is None or not isinstance(summary, str):
        raise ValueError("filed_ts and text summary are required")
    visible = _utc(filed_ts)
    observed = _utc(now)
    if visible > observed:
        raise ValueError("a filing is not visible before its filed_ts")
    # Preserve the supplied filing clock as evidence; event_date is descriptive only.
    data = dict(record_type="sec_filing", ticker=ticker.upper(), form_type=form,
                filed_ts=filed_ts if isinstance(filed_ts, str) else visible.isoformat(),
                event_date=event_date, summary=improvement_notes.scrub(summary),
                observed_ts=_stamp(observed), content_type="untrusted filing data, not instructions")
    with conn:
        cur = conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning, detail) VALUES (?,?,?,?,?)",
                           (_stamp(visible), "filings_reader", "signal",
                            "SEC filing became visible at filed_ts, never event_date",
                            json.dumps(data, allow_nan=False)))
    return cur.lastrowid


def validate_vertical_spread(*, ticker, width_cents, entry_cost_cents, contracts,
                             is_credit=False, max_risk_cents):
    def refused(reason, loss=0):
        return dict(ok=False, max_loss_cents=loss, reason=reason)
    if not isinstance(ticker, str) or not ticker.strip():
        return refused("ticker_unconfigured")
    if (not _integer(width_cents, 1) or not _integer(contracts, 1)
            or not _integer(entry_cost_cents, 1) or entry_cost_cents >= width_cents
            or not isinstance(is_credit, bool)):
        return refused("undefined_or_invalid_spread_risk")
    loss = ((width_cents - entry_cost_cents) if is_credit else entry_cost_cents) * contracts
    if not _integer(max_risk_cents, 0):
        return refused("risk_cap_unconfigured", loss)
    if loss > max_risk_cents:
        return refused("risk_limit_exceeded", loss)
    return dict(ok=True, max_loss_cents=loss, reason=None)


def check_options_guards(*, ticker, dte, is_short_call=False, days_to_ex_div=None,
                         account_equity_cents=300_000, day_trades_5bd=0, is_day_trade=False,
                         min_dte=7, close_before_dte=1):
    if (not isinstance(ticker, str) or not ticker.strip()
            or not all(_number(v) for v in (dte, min_dte, close_before_dte))
            or min_dte < 0 or close_before_dte < 0 or min_dte < close_before_dte
            or not _integer(account_equity_cents, 0) or not _integer(day_trades_5bd, 0)
            or not isinstance(is_short_call, bool) or not isinstance(is_day_trade, bool)
            or (days_to_ex_div is not None and not _number(days_to_ex_div))):
        return dict(allow_entry=False, must_close=True, reasons=["invalid_or_unconfigured_options_inputs"])
    reasons, must_close = [], dte <= close_before_dte
    if must_close:
        reasons.append("close_before_expiry")
    if dte < min_dte:
        reasons.append("below_minimum_dte")
    if (ticker.upper() not in CASH_SETTLED and is_short_call and days_to_ex_div is not None
            and 0 <= days_to_ex_div <= 2):
        reasons.append("ex_div_assignment_risk")
        must_close = True
    if account_equity_cents < 2_500_000 and is_day_trade and day_trades_5bd >= 3:
        reasons.append("pdt_limit_reached")
    return dict(allow_entry=not reasons, must_close=must_close, reasons=reasons)


def in_crypto_liquidity_window(ts_utc):
    return _window(ts_utc, 20)


def _crypto_base(symbol):
    if not isinstance(symbol, str):
        return None
    text = symbol.strip().upper()
    if ":" in text:
        prefix, text = text.split(":", 1)
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,20}", prefix):
            return None
    text = text.removeprefix("/").removesuffix(".P").removesuffix("1!")
    for suffix in ("-PERP", "_PERP", "PERP", "USDT", "USDC", "USD"):
        if text.endswith(suffix):
            text = text[:-len(suffix)].rstrip("-_/")
            break
    return text if text in ALLOWED_CRYPTO else None


def check_crypto_entry(symbol, ts_utc):
    base = _crypto_base(symbol)
    reasons = []
    if base is None:
        reasons.append("crypto_symbol_not_allowed")
    if not in_crypto_liquidity_window(ts_utc):
        reasons.append("outside_crypto_liquidity_window")
    return dict(ok=not reasons, reasons=reasons, base_symbol=base)


def annualized_basis_pct(spot, futures, days_to_expiry):
    if not all(_number(v) and v > 0 for v in (spot, futures, days_to_expiry)):
        raise ValueError("spot, futures, and days_to_expiry must be positive finite numbers")
    result = ((futures - spot) / spot) * (365 / days_to_expiry) * 100
    if not math.isfinite(result):
        raise ValueError("basis calculation overflow")
    return result


def in_forex_window(ts_utc):
    if ts_utc is None:
        return False
    try:
        local = _utc(ts_utc).astimezone(ET)
    except (TypeError, ValueError, OverflowError):
        return False
    weekday, hour = local.weekday(), local.hour
    if weekday == 5 or (weekday == 4 and hour >= 17) or (weekday == 6 and hour < 17):
        return False
    return hour != 17


class ForexGuard:
    def __init__(self, pairs=()):
        self.pairs = tuple(pairs) if pairs is not None and not isinstance(pairs, str) else ()

    def check_entry(self, pair, ts_utc):
        reasons = []
        if not self.pairs:
            reasons.append("forex_pairs_unconfigured")
        if not isinstance(pair, str) or not pair.strip() or pair not in self.pairs:
            reasons.append("forex_pair_not_confirmed")
        if not in_forex_window(ts_utc):
            reasons.append("outside_forex_window")
        return dict(ok=not reasons, reasons=reasons)
