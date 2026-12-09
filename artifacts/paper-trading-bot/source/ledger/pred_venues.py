"""Public GET-only market readers. No credentials, trading clients, or order endpoints.

Only the returned page is read (not an exhaustive market scan). Display/last-trade
prices are NOT executable asks: absent bid/ask data stays None. Callers must match
contracts and enter their own settlement Rule Sheets; matching titles is not enough.
Router fee_est is dollars PER CONTRACT, unlike predictions.py's total dollar fee.
"""
import json
import math
import urllib.parse
import urllib.request

WARNING = ("Verify each platform's own Rule Sheet before placing; never assume "
           "identical settlement sources.")


def parse_price(val):
    if isinstance(val, bool) or not isinstance(val, (int, float, str)):
        return None
    try:
        price = float(val)
    except (ValueError, OverflowError):
        return None
    return price if math.isfinite(price) and 0 <= price <= 1 else None


def _get(url, opener, timeout):
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be positive and finite")
    req = urllib.request.Request(url, headers={"Accept": "application/json",
                                              "User-Agent": "PaperResearch/1.0"}, method="GET")
    with (opener or urllib.request.urlopen)(req, timeout=timeout) as response:
        return json.load(response)


def _markets(payload):
    rows = payload.get("markets") if isinstance(payload, dict) else payload
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("invalid public markets response")
    return rows


def _kalshi_price(row, side):
    if side + "_dollars" in row:
        return parse_price(row[side + "_dollars"])
    # Legacy integer-cent fields; floats/strings in [0, 1] are already dollars.
    value = row.get(side)
    if isinstance(value, int) and not isinstance(value, bool):
        return parse_price(value / 100)
    return parse_price(value)


def fetch_kalshi_markets(series_ticker, *, opener=None, timeout=15):
    if not isinstance(series_ticker, str) or not series_ticker.strip():
        raise ValueError("series_ticker is required")
    url = "https://external-api.kalshi.com/trade-api/v2/markets?" + urllib.parse.urlencode(
        {"series_ticker": series_ticker, "status": "open"})
    result = []
    for row in _markets(_get(url, opener, timeout)):
        if row.get("status", "open") not in ("open", "active"):
            continue
        result.append(dict(platform="kalshi", ticker=row.get("ticker"), title=row.get("title"),
                           close_time=row.get("close_time"),
                           **{side: _kalshi_price(row, side)
                              for side in ("yes_ask", "no_ask", "yes_bid", "no_bid")}))
    return result


def _amount(value):
    if isinstance(value, dict):
        if value.get("currency", "USD") != "USD":
            return None
        value = value.get("value")
    return parse_price(value)


def fetch_polymarket_markets(*, query=None, us=True, opener=None, timeout=15):
    """Return binary asks, never substitute outcomePrices/marketSides.price for asks.

    Official US docs and a public GET confirm /v1/markets. The unversioned
    /markets from the original brief returns 404. No private API fallback is used.
    query is a local case-insensitive title/ticker filter on the returned page.
    A NO ask is derived only from an actual YES bid (1-bid), not from 1-ask.
    """
    if not isinstance(us, bool) or (query is not None and not isinstance(query, str)):
        raise ValueError("us must be boolean and query must be text")
    url = ("https://gateway.polymarket.us/v1/markets?active=true&closed=false" if us
           else "https://gamma-api.polymarket.com/markets?active=true&closed=false")
    result = []
    for row in _markets(_get(url, opener, timeout)):
        if row.get("closed") is True or row.get("active") is False or row.get("archived") is True:
            continue
        ticker = row.get("slug") or row.get("ticker") or row.get("id")
        title = row.get("question") or row.get("title")
        if query and query.casefold() not in f"{ticker} {title}".casefold():
            continue
        yes = _amount(row.get("yes_ask", row.get("bestAskQuote", row.get("bestAsk"))))
        no = _amount(row.get("no_ask"))
        if no is None:
            bid = _amount(row.get("bestBidQuote", row.get("bestBid")))
            no = round(1 - bid, 10) if bid is not None else None
        result.append(dict(platform="polymarket_us" if us else "polymarket",
                           ticker=str(ticker) if ticker is not None else None, title=title,
                           yes_ask=yes, no_ask=no, close_time=row.get("endDate") or row.get("close_time")))
    return result


def polymarket_us_taker_fee(ask):
    """Polymarket US Tier 1 app/web taker fee schedule (effective Nov 25, 2026)."""
    price = parse_price(ask)
    if price is None:
        raise ValueError("ask must be a price in [0, 1]")
    if 0 < price < 1:
        return round(0.11 * price * (1.0 - price), 4)
    return 0.0


def _side_price(side):
    if not isinstance(side, dict):
        return None
    quote = side.get("quote")
    if isinstance(quote, dict):
        val = parse_price(quote.get("value"))
        if val is not None:
            return val
    return parse_price(side.get("price"))


def fetch_polymarket_weather_markets(*, station_id=None, metric="high", target_date=None,
                                     query=None, opener=None, timeout=15):
    """Read-only Polymarket US climate events reader for daily temperature markets."""
    if metric not in ("high", "low"):
        raise ValueError("metric must be 'high' or 'low'")
    url = "https://gateway.polymarket.us/v1/events?active=true&closed=false&limit=100&categories=climate"
    payload = _get(url, opener, timeout)
    events = payload.get("events") if isinstance(payload, dict) else payload
    if not isinstance(events, list) or any(not isinstance(ev, dict) for ev in events):
        raise ValueError("invalid public events response")

    temp_events = []
    for ev in events:
        if ev.get("closed") is True or ev.get("active") is False or ev.get("archived") is True:
            continue
        slug = str(ev.get("slug") or "").strip()
        if not slug.lower().startswith("temp-"):
            continue
        temp_events.append(ev)

    code = station_id.strip()[-3:].lower() if isinstance(station_id, str) and len(station_id.strip()) >= 3 else ""
    q_low = query.strip().lower() if isinstance(query, str) and query.strip() else ""
    tdate = str(target_date).strip() if target_date else ""

    matched = []
    if code and tdate:
        exact_slug = f"temp-{code}{metric}-{tdate}"
        matched = [ev for ev in temp_events if str(ev.get("slug") or "").strip().lower() == exact_slug]

    if not matched:
        for ev in temp_events:
            slug_l = str(ev.get("slug") or "").strip().lower()
            title_l = str(ev.get("title") or "").strip().lower()
            hay = f"{slug_l} {title_l}"
            if tdate and tdate not in hay:
                continue
            if code or q_low:
                if (code and code in hay) or (q_low and q_low in hay):
                    matched.append(ev)
            else:
                matched.append(ev)

    result = []
    for ev in matched:
        close_time = ev.get("endDate")
        for m in ev.get("markets") or []:
            if not isinstance(m, dict):
                continue
            if m.get("closed") is True or m.get("active") is False or m.get("archived") is True:
                continue
            yes_ask = None
            no_ask = None
            for side in m.get("marketSides") or []:
                if not isinstance(side, dict):
                    continue
                desc = str(side.get("description") or "").strip().lower()
                is_long = side.get("long")
                price = _side_price(side)
                if desc == "yes" or is_long is True:
                    yes_ask = price
                elif desc == "no" or is_long is False:
                    no_ask = price
            result.append(dict(
                platform="polymarket_us",
                ticker=m.get("slug"),
                title=m.get("title") or m.get("question") or "",
                close_time=close_time,
                yes_ask=yes_ask,
                no_ask=no_ask,
            ))
    return result


def kalshi_taker_fee(ask):
    price = parse_price(ask)
    if price is None:
        raise ValueError("ask must be a price in [0, 1]")
    return math.ceil(0.07 * price * (1 - price) * 100) / 100


def best_venue(student_prob, quotes, *, min_edge=0.03):
    """Rank owner-matched quotes for ONE outcome. Fees must be explicit per-contract dollars.

    This does not establish that two venues use the same settlement source.
    Invalid quotes raise rather than silently treating unknown fees as zero.
    """
    probability = parse_price(student_prob)
    threshold = parse_price(min_edge)
    if probability is None or threshold is None:
        raise ValueError("probability and min_edge must be in [0, 1]")
    ranked = []
    for quote in quotes:
        ask = parse_price(quote.get("ask"))
        fee = quote.get("fee_est")
        if (ask is None or isinstance(fee, bool) or not isinstance(fee, (float, int))
                or not math.isfinite(fee) or fee < 0
                or any(not isinstance(quote.get(k), str) or not quote[k].strip()
                       for k in ("platform", "market_type"))):
            raise ValueError("quote requires platform, market_type, valid ask and explicit nonnegative fee_est")
        cost = ask + fee
        ranked.append(dict(quote, ask=ask, fee_est=fee, net_cost=cost, edge=probability - cost))
    ranked.sort(key=lambda q: q["edge"], reverse=True)
    best = next((q for q in ranked if q["ask"] > 0 and q["net_cost"] < 1
                 and (q["edge"] >= threshold or math.isclose(q["edge"], threshold, rel_tol=0, abs_tol=1e-12))), None)
    return dict(best=best, ranked=ranked, warning=WARNING)


def _is_yes_settled(payload):
    if not isinstance(payload, dict):
        return False
    for key in ("settlement", "settlementPrice", "settlement_price", "price"):
        val = _amount(payload.get(key))
        if val is not None and val >= 0.99:
            return True
    outcome = str(payload.get("outcome") or payload.get("winningOutcome") or "").strip().lower()
    if outcome == "yes":
        return True
    return False


def fetch_polymarket_weather_settlement(*, station_id, metric="high", target_date,
                                        opener=None, timeout=15):
    """Read-only lookup of the winning Polymarket US weather bracket for a past target_date."""
    if metric not in ("high", "low"):
        raise ValueError("metric must be 'high' or 'low'")
    code = station_id.strip()[-3:].lower() if isinstance(station_id, str) and len(station_id.strip()) >= 3 else ""
    tdate = str(target_date or "").strip()
    if not code or not tdate:
        return None
    exact_slug = f"temp-{code}{metric}-{tdate}"

    ev = None
    try:
        data = _get(f"https://gateway.polymarket.us/v1/events/slug/{urllib.parse.quote(exact_slug)}", opener, timeout)
        if isinstance(data, dict):
            ev = data.get("event") if isinstance(data.get("event"), dict) else data
    except Exception:
        ev = None

    if not ev or not isinstance(ev.get("markets"), list):
        try:
            payload = _get("https://gateway.polymarket.us/v1/events?closed=true&limit=100&categories=climate", opener, timeout)
            events = payload.get("events") if isinstance(payload, dict) else payload
            if isinstance(events, list):
                for row in events:
                    if not isinstance(row, dict):
                        continue
                    slug_l = str(row.get("slug") or "").strip().lower()
                    if slug_l == exact_slug or (slug_l.startswith("temp-") and code in slug_l and tdate in slug_l):
                        ev = row
                        break
        except Exception:
            return None

    if not isinstance(ev, dict):
        return None

    winners = []
    for m in ev.get("markets") or []:
        if not isinstance(m, dict):
            continue
        m_slug = str(m.get("slug") or "").strip()
        label = str(m.get("title") or m.get("question") or "").strip()
        if not label:
            continue
        won = _is_yes_settled(m)
        if not won and m.get("closed") is True:
            for side in m.get("marketSides") or []:
                if not isinstance(side, dict):
                    continue
                desc = str(side.get("description") or "").strip().lower()
                if desc == "yes" or side.get("long") is True:
                    if side.get("winner") is True or (_side_price(side) is not None and _side_price(side) >= 0.99):
                        won = True
                        break
        if not won and m_slug:
            try:
                s_payload = _get(f"https://gateway.polymarket.us/v1/markets/{urllib.parse.quote(m_slug)}/settlement", opener, timeout)
                won = _is_yes_settled(s_payload)
            except Exception:
                pass
        if won:
            winners.append((label, m_slug))

    if len(winners) == 1:
        return {
            "winning_outcome": winners[0][0],
            "market_slug": winners[0][1],
            "event_slug": str(ev.get("slug") or exact_slug),
        }
    return None
