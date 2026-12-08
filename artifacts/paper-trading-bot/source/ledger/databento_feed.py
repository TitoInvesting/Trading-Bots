"""Cost-capped historical CME futures downloader for Databento (paper research only).

Uses Python standard library only. Never logs, prints, or places the API key in URLs.
Always checks metadata.get_cost BEFORE calling timeseries.get_range.
"""
import base64
import copy
import csv
import io
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

import alerts
import data_health
import ledger_chain as lc

COST_URL = "https://hist.databento.com/v0/metadata.get_cost"
DATASET_RANGE_URL = "https://hist.databento.com/v0/metadata.get_dataset_range"
RANGE_URL = "https://hist.databento.com/v0/timeseries.get_range"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("Databento redirects are refused")


def _auth_header(api_key=None):
    key = api_key if api_key is not None else os.environ.get("DATABENTO_API_KEY")
    if not isinstance(key, str) or not key.strip():
        raise RuntimeError("Databento API key is not configured (set DATABENTO_API_KEY)")
    encoded = base64.b64encode(f"{key.strip()}:".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {encoded}"}


def _post_form(url, params, *, api_key=None, opener=None, timeout=20, max_bytes=None):
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a positive finite number")
    headers = _auth_header(api_key)
    headers["Content-Type"] = "application/x-www-form-urlencoded"
    body = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    open_fn = opener or urllib.request.build_opener(_NoRedirect()).open
    try:
        with open_fn(req, timeout=timeout) as resp:
            if max_bytes is not None:
                raw = resp.read(max_bytes + 1)
                if len(raw) > max_bytes:
                    raise ValueError("oversized Databento response")
            else:
                raw = resp.read()
            return raw.decode("utf-8")
    except urllib.error.HTTPError as err:
        code = err.code
        err.close()
        raise RuntimeError(f"Databento HTTP {code}") from None
    except ValueError:
        raise
    except Exception:
        raise RuntimeError("Databento request failed") from None


def _get_query(url, params, *, api_key=None, opener=None, timeout=20, max_bytes=None):
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a positive finite number")
    headers = _auth_header(api_key)
    query = urllib.parse.urlencode(params)
    full_url = f"{url}?{query}" if query else url
    req = urllib.request.Request(full_url, headers=headers, method="GET")
    open_fn = opener or urllib.request.build_opener(_NoRedirect()).open
    try:
        with open_fn(req, timeout=timeout) as resp:
            if max_bytes is not None:
                raw = resp.read(max_bytes + 1)
                if len(raw) > max_bytes:
                    raise ValueError("oversized Databento response")
            else:
                raw = resp.read()
            return raw.decode("utf-8")
    except urllib.error.HTTPError as err:
        code = err.code
        err.close()
        raise RuntimeError(f"Databento HTTP {code}") from None
    except ValueError:
        raise
    except Exception:
        raise RuntimeError("Databento request failed") from None

def estimate_cost(databento_symbol, schema, start, end, *, dataset="GLBX.MDP3", stype_in="continuous",
                  api_key=None, opener=None, timeout=20) -> float:
    """Query Databento metadata.get_cost (free) and return estimated USD cost as float."""
    params = dict(
        dataset=dataset,
        symbols=databento_symbol,
        schema=schema,
        start=start,
        end=end,
        stype_in=stype_in,
    )
    text = _post_form(COST_URL, params, api_key=api_key, opener=opener, timeout=timeout, max_bytes=1_000_000)
    try:
        parsed = json.loads(text.strip())
        if isinstance(parsed, bool):
            raise ValueError("boolean cost")
        cost = float(parsed)
    except (ValueError, TypeError):
        raise RuntimeError("Databento metadata.get_cost returned invalid cost") from None
    if not math.isfinite(cost) or cost < 0:
        raise RuntimeError("Databento metadata.get_cost returned non-finite or negative cost")
    return cost


def _normalize_ts(raw):
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("missing timestamp")
    cleaned = re.sub(r"\.\d+(?=(?:Z|[+-]\d{2}:?\d{2})$)", "", raw.strip())
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        raise ValueError("timestamp missing timezone")
    return dt.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_databento_rows(text, *, back_adjust=True):
    cleaned_text = (text or "").lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(cleaned_text))
    rows = []
    bad = 0
    for row in reader:
        if not row or all(v is None or not str(v).strip() for v in row.values()):
            continue
        try:
            ts = _normalize_ts(row["ts_event"])
            o = float(row["open"])
            h = float(row["high"])
            l = float(row["low"])
            c = float(row["close"])
            if any(not math.isfinite(v) or v <= 0 for v in (o, h, l, c)):
                raise ValueError("non-positive or non-finite price")
            if not (l <= min(o, c) <= max(o, c) <= h):
                raise ValueError("invalid OHLC ordering")
        except (KeyError, TypeError, ValueError, OverflowError):
            bad += 1
            continue
        inst_id = (row.get("instrument_id") or "").strip()
        rows.append((ts, inst_id, dict(ts=ts, o=o, h=h, l=l, c=c)))

    rows.sort(key=lambda item: item[0])
    bars = [item[2] for item in rows]
    inst_ids = [item[1] for item in rows]
    rolls = []

    if back_adjust:
        for i in range(1, len(bars)):
            prev_id, cur_id = inst_ids[i - 1], inst_ids[i]
            if prev_id and cur_id and cur_id != prev_id:
                delta = bars[i]["o"] - bars[i - 1]["c"]
                for j in range(i):
                    for k in ("o", "h", "l", "c"):
                        bars[j][k] = round(bars[j][k] + delta, 6)
                rolls.append({
                    "ts": bars[i]["ts"],
                    "from_id": prev_id,
                    "to_id": cur_id,
                    "delta": round(delta, 4),
                })

    return {"bars": bars, "rolls": rolls, "bad": bad, "inst_ids": inst_ids}


def parse_databento_csv(text, *, back_adjust=True):
    """Parse Databento OHLCV CSV, normalize timestamps to UTC seconds, and optionally back-adjust rolls."""
    parsed = _parse_databento_rows(text, back_adjust=back_adjust)
    return {"bars": parsed["bars"], "rolls": parsed["rolls"], "bad": parsed["bad"]}


def resample_bars(bars, minutes):
    """Aggregate sorted UTC OHLC bars into floor-aligned `minutes`-wide UTC buckets."""
    if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes <= 0 or 1440 % minutes != 0:
        raise ValueError("minutes must be a positive integer divisor of 1440")
    if not bars:
        return []
    ordered = sorted(bars, key=lambda b: b["ts"])
    out = []
    cur = None
    for bar in ordered:
        dt = datetime.fromisoformat(bar["ts"].replace("Z", "+00:00")).astimezone(timezone.utc)
        bucket_min = ((dt.hour * 60 + dt.minute) // minutes) * minutes
        bucket_ts = dt.replace(
            hour=bucket_min // 60, minute=bucket_min % 60, second=0, microsecond=0
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        if cur is None or cur["ts"] != bucket_ts:
            cur = dict(ts=bucket_ts, o=bar["o"], h=bar["h"], l=bar["l"], c=bar["c"])
            out.append(cur)
        else:
            if bar["h"] > cur["h"]:
                cur["h"] = bar["h"]
            if bar["l"] < cur["l"]:
                cur["l"] = bar["l"]
            cur["c"] = bar["c"]
    return out


def save_bars_csv(path, instrument, bars):
    """Write standard `instrument,ts,o,h,l,c` CSV compatible with market_data.load_csv."""
    parent = os.path.dirname(str(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["instrument", "ts", "o", "h", "l", "c"])
        def dataset_range(dataset="GLBX.MDP3", *, api_key=None, opener=None, timeout=20) -> dict:
            """Query free Databento metadata.get_dataset_range and return {'start': iso_utc, 'end': iso_utc}."""
            text = _get_query(
                DATASET_RANGE_URL,
                {"dataset": dataset},
                api_key=api_key,
                opener=opener,
                timeout=timeout,
                max_bytes=1_000_000,
            )
        for b in bars:
            writer.writerow([instrument, b["ts"], b["o"], b["h"], b["l"], b["c"]])


def fetch_and_save(conn, *, instrument, databento_symbol, schema, start, end, out_csv,
                   max_cost_usd=1.00, resample_minutes=None, back_adjust=True,
                   dataset="GLBX.MDP3", stype_in="continuous", api_key=None, opener=None, timeout=120):
    """Cost-gated historical download: checks cost first, downloads CSV, back-adjusts, validates, saves, and logs."""
    if isinstance(max_cost_usd, bool) or not isinstance(max_cost_usd, (int, float)) or not math.isfinite(max_cost_usd) or max_cost_usd < 0:
        raise ValueError("max_cost_usd must be a finite non-negative number")

    cost = estimate_cost(
        databento_symbol, schema, start, end,
        dataset=dataset, stype_in=stype_in, api_key=api_key, opener=opener,
    )
    if cost > max_cost_usd:
        raise ValueError(f"Estimated Databento cost ${cost:.4f} exceeds max_cost_usd ${max_cost_usd:.4f}")

    params = dict(
        dataset=dataset,
        symbols=databento_symbol,
        schema=schema,
        start=start,
        end=end,
        stype_in=stype_in,
        encoding="csv",
        pretty_px="true",
        pretty_ts="true",
    )
    csv_text = _post_form(RANGE_URL, params, api_key=api_key, opener=opener, timeout=timeout)
    parsed = parse_databento_csv(csv_text, back_adjust=back_adjust)
    raw_bars = len(parsed["bars"])
    bars = resample_bars(parsed["bars"], resample_minutes) if resample_minutes is not None else parsed["bars"]

    health = data_health.check_bars(bars)
    if not health["ok"]:
        raise ValueError("Databento bars failed health checks: " + "; ".join(health["issues"]))

    save_bars_csv(out_csv, instrument, bars)

    detail = {
        "instrument": instrument,
        "databento_symbol": databento_symbol,
        "schema": schema,
        "start": start,
        "end": end,
        "cost_usd": cost,
        "raw_bars": raw_bars,
        "saved_bars": len(bars),
        "rolls": parsed["rolls"],
    }
    if conn is not None:
        conn.execute(
            "INSERT INTO log_events (ts, actor, kind, reasoning, detail) VALUES (?,?,?,?,?)",
            (
                lc.utc_now(),
                "databento",
                "note",
                f"downloaded {len(bars)} {instrument} bars from Databento ({databento_symbol}, {schema})",
                json.dumps(detail),
            ),
        )
        conn.commit()

    return {
        "cost_usd": cost,
        "raw_bars": raw_bars,
        "saved_bars": len(bars),
        "rolls": parsed["rolls"],
        "bad": parsed["bad"],
        "out_csv": str(out_csv),
    }


def _parse_utc(ts_iso):
    return datetime.fromisoformat(ts_iso.replace("Z", "+00:00")).astimezone(timezone.utc)


def dataset_range(dataset="GLBX.MDP3", *, api_key=None, opener=None, timeout=20) -> dict:
    """Query free Databento metadata.get_dataset_range and return {'start': iso_utc, 'end': iso_utc}."""
    text = _get_query(
        DATASET_RANGE_URL,
        {"dataset": dataset},
        api_key=api_key,
        opener=opener,
        timeout=timeout,
        max_bytes=1_000_000,
    )
    try:
        payload = json.loads(text.strip())
        if not isinstance(payload, dict):
            raise ValueError("expected JSON object")
        start_iso = _normalize_ts(payload["start"])
        end_iso = _normalize_ts(payload["end"])
    except (KeyError, TypeError, ValueError):
        raise RuntimeError("Databento metadata.get_dataset_range returned invalid payload") from None
    return {"start": start_iso, "end": end_iso}


def _today_databento_spend(conn, today_utc=None) -> float:
    """Sum today's logged Databento USD spend from log_events (works on SQLite & PostgreSQL)."""
    if conn is None:
        return 0.0
    day = (today_utc or lc.utc_now())[:10]
    day_start = f"{day}T00:00:00Z"
    total = 0.0
    rows = conn.execute(
        "SELECT ts, detail FROM log_events WHERE actor = 'databento' AND kind = 'note' AND ts >= ?",
        (day_start,),
    ).fetchall()
    for ts, detail in rows:
        if not detail or not str(ts).startswith(day):
            continue
        try:
            data = json.loads(detail)
            cost = float(data.get("cost_usd", 0.0))
            if math.isfinite(cost) and cost > 0:
                total += cost
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
    return total


class IncrementalDatabentoFeed:
    """Cost-capped incremental Databento polling feed implementing the ReplayFeed interface.

    Seeds once up to dataset_range()['end'], then fetches ONLY timestamps strictly newer than
    last_raw_ts + 1s. Never places orders; fails closed if per-fetch or daily cost caps are exceeded.
    """

    def __init__(self, conn, *, symbols_map, schema="ohlcv-1m", resample_minutes=30, seed_days=5,
                 max_cost_per_fetch_usd=0.05, max_daily_cost_usd=0.25, fetch_interval_seconds=1800,
                 api_key=None, opener=None, notify=None, dataset="GLBX.MDP3", stype_in="continuous",
                 seed_max_cost_usd=0.25, clock=None):
        if not isinstance(symbols_map, dict) or not symbols_map:
            raise ValueError("symbols_map must be a non-empty dict of {instrument: databento_symbol}")
        for name, val in (
            ("max_cost_per_fetch_usd", max_cost_per_fetch_usd),
            ("max_daily_cost_usd", max_daily_cost_usd),
            ("seed_max_cost_usd", seed_max_cost_usd),
            ("fetch_interval_seconds", fetch_interval_seconds),
        ):
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0:
                raise ValueError(f"{name} must be a finite non-negative number")
        if isinstance(seed_days, bool) or not isinstance(seed_days, int) or seed_days < 1:
            raise ValueError("seed_days must be a positive integer")
        if resample_minutes is not None:
            resample_bars([], resample_minutes)

        self.conn = conn
        self._symbols_map = {k.strip().upper(): v.strip() for k, v in symbols_map.items()}
        self.schema = schema
        self.resample_minutes = resample_minutes
        self.seed_days = seed_days
        self.max_cost_per_fetch_usd = float(max_cost_per_fetch_usd)
        self.max_daily_cost_usd = float(max_daily_cost_usd)
        self.seed_max_cost_usd = float(seed_max_cost_usd)
        self.fetch_interval_seconds = float(fetch_interval_seconds)
        self.api_key = api_key
        self.opener = opener
        self.notify = notify
        self.dataset = dataset
        self.stype_in = stype_in
        self._clock = clock or time.monotonic

        self._last_poll_mono = None
        self._raw_bars = {inst: [] for inst in self._symbols_map}
        self._last_raw_ts = {inst: None for inst in self._symbols_map}
        self._last_inst_id = {inst: "" for inst in self._symbols_map}
        self._bars = {inst: [] for inst in self._symbols_map}
        self._mem_daily_spend = 0.0

    def instruments(self):
        return list(self._symbols_map.keys())

    def history(self, inst):
        return copy.deepcopy(self._bars[inst])

    def last(self, inst):
        bars = self._bars[inst]
        return dict(bars[-1]) if bars else None

    def now_ts(self):
        return max((bars[-1]["ts"] for bars in self._bars.values() if bars), default=None)

    def _refuse_cost(self, inst, reason):
        now = lc.utc_now()
        if self.conn is not None:
            self.conn.execute(
                "INSERT INTO log_events (ts, actor, kind, reasoning) VALUES (?,?,?,?)",
                (now, "databento", "error", f"{inst}: {reason}"),
            )
            self.conn.commit()
            alerts.raise_alert(
                self.conn,
                source="databento",
                severity="attention",
                title=f"Databento cost cap refused {inst} fetch",
                detail=reason,
                dedupe_key=f"databento-cost-{inst}",
                quiet_hours=1,
                now=now,
                notify=self.notify,
            )

    def advance(self):
        now_mono = self._clock()
        if self._last_poll_mono is not None and (now_mono - self._last_poll_mono) < self.fetch_interval_seconds:
            return False
        self._last_poll_mono = now_mono

        rng = dataset_range(self.dataset, api_key=self.api_key, opener=self.opener)
        end_iso = rng["end"]
        changed = False

        for inst, db_sym in self._symbols_map.items():
            last_raw = self._last_raw_ts[inst]
            is_seed = last_raw is None
            if is_seed:
                seed_start_dt = _parse_utc(end_iso) - timedelta(days=self.seed_days)
                start_iso = max(rng["start"], seed_start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"))
                fetch_cap = max(self.max_cost_per_fetch_usd, self.seed_max_cost_usd)
            else:
                if last_raw >= end_iso:
                    continue
                next_dt = _parse_utc(last_raw) + timedelta(seconds=1)
                start_iso = next_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                if start_iso >= end_iso:
                    continue
                fetch_cap = self.max_cost_per_fetch_usd

            cost = estimate_cost(
                db_sym, self.schema, start_iso, end_iso,
                dataset=self.dataset, stype_in=self.stype_in,
                api_key=self.api_key, opener=self.opener,
            )
            today_spend = _today_databento_spend(self.conn) if self.conn is not None else self._mem_daily_spend
            if cost > fetch_cap:
                self._refuse_cost(
                    inst,
                    f"estimated cost ${cost:.4f} exceeds per-fetch cap ${fetch_cap:.4f} ({start_iso}..{end_iso})",
                )
                return False
            if today_spend + cost > self.max_daily_cost_usd:
                self._refuse_cost(
                    inst,
                    f"daily spend ${today_spend:.4f} + ${cost:.4f} exceeds daily cap ${self.max_daily_cost_usd:.4f}",
                )
                return False

            params = dict(
                dataset=self.dataset,
                symbols=db_sym,
                schema=self.schema,
                start=start_iso,
                end=end_iso,
                stype_in=self.stype_in,
                encoding="csv",
                pretty_px="true",
                pretty_ts="true",
            )
            csv_text = _post_form(RANGE_URL, params, api_key=self.api_key, opener=self.opener, timeout=120)
            parsed = _parse_databento_rows(csv_text, back_adjust=True)
            new_bars = parsed["bars"]
            new_ids = parsed["inst_ids"]
            rolls = list(parsed["rolls"])

            if last_raw is not None:
                filtered = [(b, iid) for b, iid in zip(new_bars, new_ids) if b["ts"] > last_raw]
                new_bars = [item[0] for item in filtered]
                new_ids = [item[1] for item in filtered]

            self._mem_daily_spend += cost
            if new_bars:
                if self._raw_bars[inst]:
                    prev_id = self._last_inst_id[inst]
                    first_id = new_ids[0]
                    if prev_id and first_id and first_id != prev_id:
                        delta = new_bars[0]["o"] - self._raw_bars[inst][-1]["c"]
                        for old_bar in self._raw_bars[inst]:
                            for k in ("o", "h", "l", "c"):
                                old_bar[k] = round(old_bar[k] + delta, 6)
                        rolls.insert(0, {
                            "ts": new_bars[0]["ts"],
                            "from_id": prev_id,
                            "to_id": first_id,
                            "delta": round(delta, 4),
                        })
                self._raw_bars[inst].extend(new_bars)
                self._last_raw_ts[inst] = self._raw_bars[inst][-1]["ts"]
                if new_ids[-1]:
                    self._last_inst_id[inst] = new_ids[-1]

            resampled = (
                resample_bars(self._raw_bars[inst], self.resample_minutes)
                if self.resample_minutes is not None
                else copy.deepcopy(self._raw_bars[inst])
            )
            detail = {
                "instrument": inst,
                "databento_symbol": db_sym,
                "schema": self.schema,
                "start": start_iso,
                "end": end_iso,
                "cost_usd": cost,
                "raw_bars": len(new_bars),
                "saved_bars": len(resampled),
                "rolls": rolls,
            }
            if self.conn is not None:
                self.conn.execute(
                    "INSERT INTO log_events (ts, actor, kind, reasoning, detail) VALUES (?,?,?,?,?)",
                    (
                        lc.utc_now(),
                        "databento",
                        "note",
                        f"incremental fetch {len(new_bars)} raw {inst} bars ({db_sym}, {self.schema})",
                        json.dumps(detail),
                    ),
                )
                self.conn.commit()

            if not resampled:
                continue
            health = (
                data_health.guard_and_alert(self.conn, inst, resampled, notify=self.notify)
                if self.conn is not None
                else data_health.check_bars(resampled)
            )
            if not health["ok"]:
                continue

            prev_latest = self._bars[inst][-1]["ts"] if self._bars[inst] else None
            self._bars[inst] = resampled
            if prev_latest is None or resampled[-1]["ts"] > prev_latest:
                changed = True

        return changed and all(bool(self._bars[i]) for i in self._symbols_map)
