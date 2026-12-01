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
