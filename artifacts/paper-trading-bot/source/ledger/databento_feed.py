"""Cost-capped historical CME futures downloader for Databento (paper research only).

Uses Python standard library only. Never logs, prints, or places the API key in URLs.
Always checks metadata.get_cost BEFORE calling timeseries.get_range.
"""
import base64
import csv
import io
import json
import math
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import data_health
import ledger_chain as lc

COST_URL = "https://hist.databento.com/v0/metadata.get_cost"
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


def parse_databento_csv(text, *, back_adjust=True):
    """Parse Databento OHLCV CSV, normalize timestamps to UTC seconds, and optionally back-adjust rolls."""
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

    return {"bars": bars, "rolls": rolls, "bad": bad}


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
