"""Lucid Trading rules, FUTURES ONLY (2026-11-14). Nothing here touches other firms or markets.

Three things the circuit breaker and watchdog could not do before:
 1. Intraday trailing max loss limit (MLL). Lucid's line trails the highest real-time equity (open
    profit included) and locks at start balance + $100 once the account passes start + MLL + $100.
    The bots stop at a safety buffer (default 80% of the MLL) so they quit before Lucid's line.
 2. Daily loss limit (DLL), where switched on: a session day runs from 6 PM New York time.
 3. News: on LucidDaily, trading around USD red-folder news is a hard breach. The account must be flat
    from 1 minute before to 1 minute after; the bots use bigger margins (settings in lucid_rules).
    If the news calendar is missing or stale the breaker refuses new risk (fails closed).
Hedging across accounts lives in circuit_breaker (correlation_groups); Lucid lists only categories
(equities, metals, energies), so whole categories are treated as one group. Verify with Lucid.

Sources: support.lucidtrading.com Rules and Guidelines + LucidDaily collections (read 2026-11-14).
Known gaps: equity is sampled (a spike between samples is missed; sample every few seconds while a
position is open); the combined size cap (4 minis or 40 micros) is not yet enforced across instruments;
the DLL reset time and whether open P&L counts toward it are not stated by Lucid (we assume the
6 PM ET session start and count open losses).
"""
import math
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

import prop_accounts as pa

FIRM = "Lucid"
RULES_URL = "https://support.lucidtrading.com/en/collections/12931279-rules-and-guidelines"
NY = ZoneInfo("America/New_York")
FMT = "%Y-%m-%dT%H:%M:%SZ"
MARK_MAX_AGE_S = 120          # the breaker refuses new risk if the watchdog has not sampled this recently
CALENDAR_MAX_AGE_H = 24

# LucidDaily, from Lucid's evaluation / funded / drawdown / daily-loss pages (dollars).
DAILY_SIZES = {
    25_000:  dict(mll=1_000, dll=600,   target=1_250, minis=2),
    50_000:  dict(mll=2_000, dll=1_200, target=3_000, minis=4),
    100_000: dict(mll=3_000, dll=1_800, target=6_000, minis=6),
    150_000: dict(mll=4_500, dll=2_700, target=9_000, minis=10),
}

# Lucid says "equities, metals, energies, etc." without a full list: whole categories (assumption).
CORRELATION = {
    "equity_index": ["ES", "MES", "NQ", "MNQ", "YM", "MYM", "RTY", "M2K"],
    "metals": ["GC", "MGC", "SI", "SIL", "HG", "MHG", "PL"],
    "energies": ["CL", "MCL", "QM", "NG", "MNG", "RB", "HO"],
}
MICRO_TO_FULL = {"MES": "ES", "MNQ": "NQ", "MYM": "YM", "M2K": "RTY", "MGC": "GC", "SIL": "SI",
                 "MHG": "HG", "MCL": "CL", "MNG": "NG"}


def _parse(ts):
    return datetime.strptime(ts, FMT).replace(tzinfo=timezone.utc)


def _fmt(dt):
    return dt.astimezone(timezone.utc).strftime(FMT)


def _now():
    return _fmt(datetime.now(timezone.utc))


def session_start(now):
    """Start of the current futures session day: 6 PM New York time (assumption for the DLL)."""
    dt = _parse(now).astimezone(NY)
    start = dt.replace(hour=18, minute=0, second=0, microsecond=0)
    if dt < start:
        start -= timedelta(days=1)
    return _fmt(start)


# ---- setup ---------------------------------------------------------------------------

def seed_groups(conn):
    """Fill the hedging groups for Lucid, and the micro-to-full-size map. Safe to run twice."""
    for group, symbols in CORRELATION.items():
        for s in symbols:
            conn.execute("INSERT OR IGNORE INTO correlation_groups (firm, instrument, group_name) VALUES (?,?,?)",
                         (FIRM, s, group))
    for micro, full in MICRO_TO_FULL.items():
        conn.execute("INSERT OR IGNORE INTO instrument_groups (instrument, underlying) VALUES (?,?)", (micro, full))
        conn.execute("INSERT OR IGNORE INTO instrument_groups (instrument, underlying) VALUES (?,?)", (full, full))
    conn.commit()


def set_lucid_rules(conn, account_id, *, plan, start_balance_cents, mll_cents, dll_cents=None,
                    buffer_pct=80.0, news_flat_required=None, max_minis=None, note=None, now=None, **timing):
    ok = conn.execute("SELECT 1 FROM prop_accounts_current WHERE account_id = ? AND firm = ?",
                      (account_id, FIRM)).fetchone()
    if not ok:
        raise ValueError("this is not a Lucid prop account")
    if news_flat_required is None:
        news_flat_required = 1 if plan == "daily" else 0
    cols = {k: v for k, v in timing.items() if k in ("news_block_before_s", "news_flat_before_s", "news_after_s",
                                                     "close_et", "close_margin_s", "block_close_s")}
    if max_minis is not None:
        cols["max_tenths"] = int(round(max_minis * 10))
    names = ["ts", "account_id", "plan", "start_balance_cents", "mll_cents", "dll_cents", "buffer_pct",
             "news_flat_required", "note", *cols]
    vals = [now or _now(), account_id, plan, start_balance_cents, mll_cents, dll_cents, buffer_pct,
            1 if news_flat_required else 0, note, *cols.values()]
    conn.execute(f"INSERT INTO lucid_rules ({','.join(names)}) VALUES ({','.join('?' * len(vals))})", vals)
    conn.commit()


def add_lucid_account(conn, *, name, size_dollars, instrument_caps, rules_checked_on, stage="funded",
                      dll_on=True, mode="live", buffer_pct=80.0, now=None, **kw):
    """Create a LucidDaily account with Lucid's own numbers. Locked until Tito's go-ahead (live)."""
    if size_dollars not in DAILY_SIZES:
        raise ValueError(f"LucidDaily sizes are {sorted(DAILY_SIZES)}")
    s = DAILY_SIZES[size_dollars]
    now = now or _now()
    caps = pa.firm_rules(conn, FIRM)
    if caps is None or caps[4] < rules_checked_on:
        pa.set_firm_rules(conn, FIRM, rules_source=RULES_URL, rules_checked_on=rules_checked_on,
                          max_accounts=10, max_funded_accounts=5, hedging_allowed=False, now=now)
    rs_name = f"lucid-daily-{size_dollars // 1000}k" + ("" if dll_on else "-nodll")
    if conn.execute("SELECT 1 FROM prop_rule_sets WHERE name = ?", (rs_name,)).fetchone() is None:
        conn.execute("INSERT INTO prop_rule_sets (name, drawdown_type, max_drawdown_cents, daily_loss_cents, "
                     "consistency_pct, profit_target_cents) VALUES (?,?,?,?,?,?)",
                     (rs_name, "trailing", s["mll"] * 100, s["dll"] * 100 if dll_on else None, None,
                      s["target"] * 100))
        conn.commit()
    acct = pa.add_prop_account(conn, name=name, firm=FIRM, platform=kw.pop("platform", "lucid"),
                               rule_set_name=rs_name, size_cents=size_dollars * 100,
                               instrument_caps=instrument_caps, stage=stage, mode=mode,
                               buffer_pct=buffer_pct, now=now, **kw)
    set_lucid_rules(conn, acct, plan="daily", start_balance_cents=size_dollars * 100, mll_cents=s["mll"] * 100,
                    dll_cents=s["dll"] * 100 if dll_on else None, buffer_pct=buffer_pct,
                    max_minis=s["minis"], now=now)
    seed_groups(conn)
    seed_closures(conn)
    return acct


def rules(conn, account_id):
    r = conn.execute(
        "SELECT plan, start_balance_cents, mll_cents, dll_cents, lock_offset_cents, buffer_pct, news_flat_required, "
        "news_block_before_s, news_flat_before_s, news_after_s, max_tenths, close_et, close_margin_s, block_close_s "
        "FROM lucid_rules_current WHERE account_id = ?",
        (account_id,)).fetchone()
    if r is None:
        return None
    keys = ("plan", "start", "mll", "dll", "lock_offset", "buffer_pct", "news_required", "block_before",
            "flat_before", "after", "max_tenths", "close_et", "close_margin", "block_close")
    return dict(zip(keys, r))


# ---- equity and the intraday trailing line --------------------------------------------

def record_mark(conn, account_id, open_pnl_cents, now=None):
    now = now or _now()
    bal = conn.execute("SELECT COALESCE(SUM(amount_cents),0) FROM entries WHERE account_id = ?",
                       (account_id,)).fetchone()[0]
    conn.execute("INSERT INTO equity_marks (ts, account_id, open_pnl_cents, balance_cents, equity_cents) "
                 "VALUES (?,?,?,?,?)", (now, account_id, int(open_pnl_cents), bal, bal + int(open_pnl_cents)))
    conn.commit()


def latest_mark(conn, account_id, now):
    """The newest equity sample, or None if there is none or it is older than MARK_MAX_AGE_S."""
    row = conn.execute("SELECT ts, open_pnl_cents FROM equity_marks WHERE account_id = ? ORDER BY id DESC LIMIT 1",
                       (account_id,)).fetchone()
    if row is None:
        return None
    age = (_parse(now) - _parse(row[0])).total_seconds()
    if age > MARK_MAX_AGE_S or age < -MARK_MAX_AGE_S:
        return None
    return row[1]


def equity_state(conn, account_id, r, open_pnl_cents):
    bal = conn.execute("SELECT COALESCE(SUM(amount_cents),0) FROM entries WHERE account_id = ?",
                       (account_id,)).fetchone()[0]
    equity = bal + int(open_pnl_cents)
    running = peak = 0
    for (amount,) in conn.execute(
            "SELECT amount_cents FROM entries WHERE account_id = ? "
            "AND entry_type NOT IN ('withdrawal','transfer_out','payout') ORDER BY id", (account_id,)):
        running += amount
        peak = max(peak, running)
    mark_peak = conn.execute("SELECT MAX(equity_cents) FROM equity_marks WHERE account_id = ?",
                             (account_id,)).fetchone()[0]
    peak = max(peak, mark_peak or 0, equity, r["start"])
    level = min(peak - r["mll"], r["start"] + r["lock_offset"])        # Lucid's line
    cushion = int(math.ceil((100.0 - r["buffer_pct"]) / 100.0 * r["mll"] - 1e-9))
    stop_level = level + cushion                                         # where the bots quit
    return {"equity": equity, "peak": peak, "level": level, "stop_level": stop_level,
            "locked": peak - r["mll"] >= r["start"] + r["lock_offset"],
            "stop": equity <= stop_level, "hard_breach": equity <= level}


def dll_state(conn, account_id, r, open_pnl_cents, now):
    if r["dll"] is None:
        return {"on": False, "stop": False, "loss": 0, "stop_at": None}
    today = conn.execute(
        "SELECT COALESCE(SUM(amount_cents),0) FROM entries WHERE account_id = ? AND ts >= ? "
        "AND entry_type IN ('realized_pnl','fee','funding')", (account_id, session_start(now))).fetchone()[0]
    today += min(int(open_pnl_cents), 0)          # open losses count, open gains do not offset them
    stop_at = int(math.floor(r["buffer_pct"] / 100.0 * r["dll"] + 1e-9))
    return {"on": True, "loss": -today, "stop_at": stop_at, "stop": -today >= stop_at}


def loss_check(conn, account_id, now):
    """Used by the circuit breaker for orders that add risk. Returns (ok, reason)."""
    r = rules(conn, account_id)
    if r is None:
        return True, "not_a_lucid_account"
    open_pnl = latest_mark(conn, account_id, now)
    if open_pnl is None:
        return False, "lucid_no_fresh_equity_mark"
    if equity_state(conn, account_id, r, open_pnl)["stop"]:
        return False, "lucid_max_loss_cushion_reached"
    if dll_state(conn, account_id, r, open_pnl, now)["stop"]:
        return False, "lucid_daily_loss_limit"
    return True, None


# ---- news ---------------------------------------------------------------------------

def load_news_events(conn, events, *, source, range_from, range_to, now=None, counts_as_coverage=True):
    """events: [{"ts_utc","name","currency","impact"}]. Only USD high-impact ones are kept.
    range_from/range_to say what stretch of time the calendar covers; outside it the breaker fails closed."""
    now = now or _now()
    kept = [e for e in events if str(e["currency"]).upper() == "USD" and str(e["impact"]).lower() == "high"]
    for e in kept:
        _parse(e["ts_utc"])                                   # must be a real timestamp
    for e in kept:
        conn.execute("INSERT INTO news_events (ts_utc, name, currency, impact, source, loaded_ts) VALUES (?,?,?,?,?,?)",
                     (e["ts_utc"], e["name"], "USD", "high", source, now))
    if counts_as_coverage:     # an extra source of a few named events must never make the calendar look complete
        conn.execute("INSERT INTO news_calendar_loads (ts, source, range_from, range_to, event_count) VALUES (?,?,?,?,?)",
                     (now, source, range_from, range_to, len(kept)))
    conn.commit()
    return len(kept)


def news_state(conn, account_id, now):
    r = rules(conn, account_id)
    if r is None or not r["news_required"]:
        return {"required": False, "stale": False, "block_new": False, "must_be_flat": False, "event": None}
    load = conn.execute("SELECT ts, range_from, range_to FROM news_calendar_loads ORDER BY id DESC LIMIT 1").fetchone()
    nowdt = _parse(now)
    stale = (load is None or nowdt - _parse(load[0]) > timedelta(hours=CALENDAR_MAX_AGE_H)
             or not (load[1] <= now <= load[2]))
    out = {"required": True, "stale": stale, "block_new": False, "must_be_flat": False, "event": None}
    if stale:
        return out
    lo = _fmt(nowdt - timedelta(seconds=r["after"]))
    hi_block = _fmt(nowdt + timedelta(seconds=r["block_before"]))
    hi_flat = _fmt(nowdt + timedelta(seconds=r["flat_before"]))
    row = conn.execute("SELECT name, ts_utc FROM news_events WHERE ts_utc BETWEEN ? AND ? ORDER BY ts_utc LIMIT 1",
                       (lo, hi_block)).fetchone()
    if row:
        out.update(block_new=True, event=row[0], must_be_flat=lo <= row[1] <= hi_flat)
    return out


# ---- trading hours: be flat before the close -------------------------------------------

def load_closures(conn, rows):
    """rows: [(date_et 'YYYY-MM-DD', close_et 'HH:MM', note)]. Holidays and early closes, typed in by hand."""
    for d, c, note in rows:
        datetime.strptime(d, "%Y-%m-%d"); datetime.strptime(c, "%H:%M")
        conn.execute("INSERT OR REPLACE INTO market_closures (date_et, close_et, note) VALUES (?,?,?)", (d, c, note))
    conn.commit()


# Conservative guesses for 2026 holidays, NOT confirmed against CME's own schedule (its page did not list
# equity index times; a third-party summary said Thanksgiving closed, Black Friday about noon CT, Christmas
# closed). "00:00" = closed all day. Edit with load_closures once the exchange calendar is checked. The
# 2027 list is still missing.
CLOSURES_2026 = [
    ("2026-11-26", "00:00", "Thanksgiving (treated as closed; unverified)"),
    ("2026-11-27", "13:00", "Day after Thanksgiving, early close (about noon CT; unverified)"),
    ("2026-12-24", "13:00", "Christmas Eve early close (guess; unverified)"),
    ("2026-12-25", "00:00", "Christmas Day closed"),
    ("2026-12-31", "13:00", "New Year's Eve (guess; unverified)"),
    ("2027-01-01", "00:00", "New Year's Day closed"),
]


def seed_closures(conn, rows=None):
    """Adds the holiday guesses without overwriting anything typed in by hand."""
    for d, c, note in (rows or CLOSURES_2026):
        conn.execute("INSERT OR IGNORE INTO market_closures (date_et, close_et, note) VALUES (?,?,?)", (d, c, note))
    conn.commit()


def _close_dt(conn, day, default_hhmm):
    row = conn.execute("SELECT close_et FROM market_closures WHERE date_et = ?", (day.isoformat(),)).fetchone()
    hh, mm = (row[0] if row else default_hhmm).split(":")
    return datetime(day.year, day.month, day.day, int(hh), int(mm), tzinfo=NY)


def hours_state(conn, account_id, now):
    """Closed window: Lucid closes positions at close_et (4:45 PM New York on most plans) Monday to Friday,
    trading resumes 6 PM Sunday to Thursday. Returns seconds_to_close, block_new, must_flatten, closed."""
    r = rules(conn, account_id)
    if r is None:
        return {"applies": False, "closed": False, "block_new": False, "must_flatten": False, "seconds_to_close": None}
    et = _parse(now).astimezone(NY)
    wd = et.weekday()                                   # Monday = 0
    if wd == 5:
        closed = True
    elif wd == 6:
        closed = et.hour < 18
    else:
        closed = et >= _close_dt(conn, et.date(), r["close_et"]) and (wd == 4 or et.hour < 18)
    secs = None
    if not closed:
        for add in range(0, 8):
            day = et.date() + timedelta(days=add)
            if day.weekday() < 5:
                cd = _close_dt(conn, day, r["close_et"])
                if et < cd:
                    secs = int((cd - et).total_seconds())
                    break
    return {"applies": True, "closed": closed, "seconds_to_close": secs,
            "block_new": closed or (secs is not None and secs <= r["block_close"]),
            "must_flatten": closed or (secs is not None and secs <= r["close_margin"])}


# ---- size: Lucid counts minis and micros together (2 minis OR 20 micros on 25K; 4 / 40 on 50K) ----

def weight(instrument):
    """Mini-equivalents per contract: a micro is a tenth of a mini. Unknown instruments count as full minis."""
    return 0.1 if instrument in MICRO_TO_FULL else 1.0


def size_check(conn, account_id, instrument, resulting, r):
    if r["max_tenths"] is None:
        return True, None
    total = resulting * weight(instrument)
    for inst, net in conn.execute("SELECT instrument, net_quantity FROM open_positions WHERE account_id = ?",
                                  (account_id,)):
        if inst != instrument:
            total += abs(net) * weight(inst)
    if round(total * 10, 6) > r["max_tenths"] + 1e-9:
        return False, "lucid_over_size_cap"
    return True, None
