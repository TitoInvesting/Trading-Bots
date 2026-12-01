"""Offline domain forecasts and shadow decisions, never orders.

Quote inputs must have an explicit outcome_label from the caller's bucket definitions,
platform, market_type, ask, and per-contract dollar fee_est. The caller, not this code,
matches economic events/settlement rules across venues. Each evaluation records at most
one bet (the strongest qualifying edge); repeated calls are additional shadow exposure.
Return: probabilities, per-outcome routing, prediction_ids, and note_ids.
"""
import math
import os
import random
import re
import statistics

import knowledge
import pred_venues
import predictions


def _finite(value, name):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return value


def _buckets(buckets):
    result, labels = [], set()
    for bucket in buckets:
        if isinstance(bucket, str):
            match = re.fullmatch(r"above\s+(-?\d+(?:\.\d+)?)", bucket, re.I)
            if not match:
                raise ValueError("thresholds must be 'above X'")
            label, low, high = bucket, float(match[1]), None
        else:
            label, low, high = bucket
        if not isinstance(label, str) or not label.strip() or label in labels:
            raise ValueError("bucket labels must be unique non-empty strings")
        labels.add(label)
        if low is not None:
            _finite(low, "bucket lower bound")
        if high is not None:
            _finite(high, "bucket upper bound")
        if low is not None and high is not None and low >= high:
            raise ValueError("bucket bounds must increase")
        result.append((label, low, high))
    if not result:
        raise ValueError("at least one bucket is required")
    return result


def mc_bucket_probs(mean, std, buckets, *, draws=5000, seed=1):
    """Common seeded draws; half-open ranges, or overlapping 'above X' ladders.

    Exhaustive disjoint buckets sum to one; overlapping threshold ladders need not.
    Uncovered tails are not re-normalized away.
    """
    _finite(mean, "mean")
    if _finite(std, "std") <= 0:
        raise ValueError("std must be positive")
    if isinstance(draws, bool) or not isinstance(draws, int) or draws <= 0:
        raise ValueError("draws must be a positive integer")
    specs = _buckets(buckets)
    counts = {label: 0 for label, _, _ in specs}
    rng = random.Random(seed)
    for _ in range(draws):
        x = rng.gauss(mean, std)
        for label, low, high in specs:
            counts[label] += int((low is None or x >= low) and (high is None or x < high))
    return {label: n / draws for label, n in counts.items()}


class _Student:
    def __init__(self, notes_dir=None):
        self.notes_dir = notes_dir if notes_dir is not None else os.path.join(os.path.dirname(__file__), "research_notes")

    def _notes(self, conn, now):
        timestamp = predictions._now(now).strftime("%Y-%m-%dT%H:%M:%SZ")
        notes = knowledge.load_notes(self.notes_dir)
        selected = knowledge.select(conn, notes, self.student)
        # General decision/rules notes also cover NFP and FOMC, whose specific
        # identities are intentionally not in the supplied caution-note header.
        seen = {n["id"] for n in selected}
        selected.extend(n for n in knowledge.select(conn, notes, "decision", topics=["rules"])
                        if n["id"] not in seen)
        knowledge.render(conn, selected)
        knowledge.record_use(conn, selected, agent=self.student, now=timestamp)
        return [n["id"] for n in selected]

    def _pass(self, conn, event_id, reason, now, *, note_ids, probs=None, quote=None, routing=None):
        label = quote["outcome_label"] if quote else next(iter(probs or {}), "unscored")
        row = predictions.log_prediction(
            conn, event_id=event_id, student=self.student, platform=quote["platform"] if quote else "unassigned",
            market_type=self.market_type, outcome_label=label, prob=probs[label] if probs else None,
            market_ask=quote["ask"] if quote else 0, action="pass",
            reasoning=reason + "; notes: " + ", ".join(note_ids), now=now)
        return dict(probabilities=probs or {}, routing=routing or {}, prediction_ids=[row], note_ids=note_ids)

    def _evaluate(self, conn, *, event_id, probs, quotes, stake_cents, max_event_stake_cents,
                  min_edge, now, context=""):
        # Probability calculation has already completed; only now inspect market odds.
        notes = self._notes(conn, now)
        grouped = {}
        for quote in quotes:
            label = quote.get("outcome_label")
            if label not in probs or quote.get("market_type") != self.market_type:
                raise ValueError("quotes must match this student's market_type and explicit outcome_label")
            grouped.setdefault(label, []).append(quote)
        routing = {label: pred_venues.best_venue(probs[label], group, min_edge=min_edge)
                   for label, group in grouped.items()}
        candidates = [r["best"] for r in routing.values() if r["best"] is not None]
        if not candidates:
            ranked = [q for r in routing.values() for q in r["ranked"]]
            representative = max(ranked, key=lambda q: q["edge"]) if ranked else None
            return self._pass(conn, event_id, "no after-fee edge clears threshold", now,
                              note_ids=notes, probs=probs, quote=representative, routing=routing)
        quote = max(candidates, key=lambda q: q["edge"])
        if predictions.rules_status(conn, quote["platform"], self.market_type, now=now) != "ok":
            return self._pass(conn, event_id, "venue rules missing or stale", now,
                              note_ids=notes, probs=probs, quote=quote, routing=routing)
        # Convert explicit PER-CONTRACT quote fee to TOTAL fee for the existing shadow ledger.
        total_fee = quote["fee_est"] * (stake_cents / (100 * quote["ask"]))
        row = predictions.log_prediction(
            conn, event_id=event_id, student=self.student, platform=quote["platform"],
            market_type=self.market_type, outcome_label=quote["outcome_label"],
            prob=probs[quote["outcome_label"]], market_ask=quote["ask"], fee_est=total_fee,
            action="bet", stake_cents=stake_cents, max_event_stake_cents=max_event_stake_cents,
            reasoning=f"offline baseline; {context}; after-fee edge={quote['edge']:.6f}; notes: " + ", ".join(notes),
            now=now)
        return dict(probabilities=probs, routing=routing, prediction_ids=[row], note_ids=notes)


class MeteorologyStudent(_Student):
    def __init__(self, metric="high", stations=(), *, notes_dir=None):
        super().__init__(notes_dir)
        if metric not in ("high", "low"):
            raise ValueError("metric must be high or low")
        if isinstance(stations, str):
            raise ValueError("stations must be a collection of explicitly confirmed identifiers")
        self.stations = tuple(stations)
        if any(not isinstance(s, str) or not s.strip() for s in self.stations):
            raise ValueError("station identifiers must be non-empty strings")
        self.market_type = f"weather_{metric}"
        self.student = f"weather_{metric}_meteorologist"

    def forecast_probs(self, station, mean_f, std_f, buckets, *, seed=1):
        if station not in self.stations:
            raise ValueError("station is unconfirmed; owner must configure it")
        return mc_bucket_probs(mean_f, std_f, buckets, seed=seed)

    def evaluate_and_log(self, conn, *, event_id, station, mean_f, std_f, buckets, quotes,
                         stake_cents=0, max_event_stake_cents=None, min_edge=0.03, seed=1, now=None):
        if station not in self.stations:
            return self._pass(conn, event_id, "insufficient data: station unconfirmed", now,
                              note_ids=self._notes(conn, now))
        probs = self.forecast_probs(station, mean_f, std_f, buckets, seed=seed)
        return self._evaluate(conn, event_id=event_id, probs=probs, quotes=quotes, stake_cents=stake_cents,
                              max_event_stake_cents=max_event_stake_cents, min_edge=min_edge, now=now,
                              context=f"confirmed station={station}; owner-supplied forecast")


class MacroStudent(_Student):
    def __init__(self, market_type="cpi_yoy", *, notes_dir=None):
        super().__init__(notes_dir)
        if market_type not in ("cpi_yoy", "jobless_claims", "nfp", "fomc"):
            raise ValueError("unsupported macro market_type")
        self.market_type = market_type
        self.student = f"macro_{market_type}_economist"

    def evaluate_and_log(self, conn, *, event_id, nowcast_mean=None, nowcast_std=None, buckets=(),
                         quotes=(), data_anomaly=False, stake_cents=0, max_event_stake_cents=None,
                         min_edge=0.03, seed=1, now=None):
        if data_anomaly:
            return self._pass(conn, event_id, "insufficient data: macro data anomaly", now,
                              note_ids=self._notes(conn, now))
        probs = mc_bucket_probs(nowcast_mean, nowcast_std, buckets, seed=seed)
        return self._evaluate(conn, event_id=event_id, probs=probs, quotes=quotes, stake_cents=stake_cents,
                              max_event_stake_cents=max_event_stake_cents, min_edge=min_edge, now=now,
                              context="owner-supplied nowcast; numeric FOMC buckets require numeric scenarios")


class BtcShortStudent(_Student):
    def __init__(self, window="5m", *, notes_dir=None):
        super().__init__(notes_dir)
        if window not in ("5m", "15m"):
            raise ValueError("window must be 5m or 15m")
        self.window = window
        self.market_type = f"btc_{window}"
        self.student = f"btc_{window}_student"

    def evaluate_and_log(self, conn, *, event_id, bars, quotes=(), buckets=None, stake_cents=0,
                         max_event_stake_cents=None, min_edge=0.03, seed=1, now=None):
        """One-minute UTC OHLC bars; normal log-return baseline, not an oracle forecast.

        Zero drift (no short-sample momentum extrapolation); estimated sample volatility.
        Default outcomes up/down refer to the last supplied close, not any venue's oracle.
        Caller must confirm that reference/measurement window matches the owner Rule Sheet.
        """
        def insufficient(reason):
            return self._pass(conn, event_id, "insufficient data: " + reason, now,
                              note_ids=self._notes(conn, now))
        if not isinstance(bars, (list, tuple)) or len(bars) < 20:
            return insufficient("BTC needs at least 20 bars")
        import data_health
        if not data_health.check_bars(bars, max_gap_minutes=1)["ok"]:
            return insufficient("invalid BTC one-minute bars")
        times = [predictions._now(bar["ts"]) for bar in bars]
        if any((b - a).total_seconds() != 60 for a, b in zip(times, times[1:])):
            return insufficient("BTC baseline requires consecutive one-minute bars")
        closes = [bar["c"] for bar in bars]
        returns = [math.log(b / a) for a, b in zip(closes, closes[1:])]
        std = statistics.stdev(returns) * math.sqrt(int(self.window[:-1]))
        if std <= 0:
            return insufficient("BTC volatility is zero")
        # Simulate prices (not raw returns), so caller bucket bounds are BTC dollar prices.
        # The normal approximation is a deliberately simple unvalidated shadow baseline.
        probs = mc_bucket_probs(closes[-1], closes[-1] * std,
                                buckets if buckets is not None else
                                [("down", None, closes[-1]), ("up", closes[-1], None)], seed=seed)
        return self._evaluate(conn, event_id=event_id, probs=probs, quotes=quotes, stake_cents=stake_cents,
                              max_event_stake_cents=max_event_stake_cents, min_edge=min_edge, now=now,
                              context=f"BTC {self.window} zero-drift baseline; not a settlement oracle forecast")


def scan_market_structure(quotes_by_event, *, longshot_max_ask=0.12, sum_tolerance=0.05):
    """Caller groups exhaustive, mutually exclusive buckets by event, platform and market_type.

    One quote per outcome per venue. Never sum duplicate cross-platform contracts or
    overlapping threshold ladders. Structural flags are not proof of arbitrage.
    """
    if pred_venues.parse_price(longshot_max_ask) is None or pred_venues.parse_price(sum_tolerance) is None:
        raise ValueError("scanner thresholds must be in [0, 1]")
    overround, longshots = [], []
    for event_id, quotes in quotes_by_event.items():
        groups = {}
        for quote in quotes:
            ask = pred_venues.parse_price(quote.get("ask"))
            if ask is None:
                raise ValueError("scanner quotes require a valid ask")
            key = (quote["platform"], quote["market_type"])
            group = groups.setdefault(key, {})
            label = quote["outcome_label"]
            if label in group:
                raise ValueError("duplicate outcome in venue bucket set")
            group[label] = ask
            if ask <= longshot_max_ask:
                longshots.append(dict(quote, event_id=event_id, ask=ask))
        for (platform, market_type), group in groups.items():
            total = sum(group.values())
            if not 1 - sum_tolerance - 1e-12 <= total <= 1 + sum_tolerance + 1e-12:
                overround.append(dict(event_id=event_id, platform=platform, market_type=market_type,
                                      sum_asks=total, n_buckets=len(group)))
    return dict(overround_flags=overround, longshot_flags=longshots)
