"""Bots (2026-11-16). A bot looks at bars and returns an order PROPOSAL or None. It never talks to a broker:
the runner sends every proposal through the circuit breaker first.

TrendBot is a BASELINE, not an edge: Donchian-style channel breakout, ATR stop, risk-based size. It exists so the
whole loop (notes -> proposal -> breaker -> paper fill -> ledger) can be tested and scored. Its parameters are
untuned defaults. Research notes are fetched with knowledge.notes_for_prompt for the 'pattern' agent; this rule-based
bot cannot read prose, so the note ids are only logged in its reasoning (an LLM agent would receive the text).
"""
import json
import math
import os

import instruments as ins
import knowledge as kn
import paper_broker as pb
import fractional_sizing


def _atr(bars, n):
    trs = []
    for prev, cur in zip(bars[-n - 1:-1], bars[-n:]):
        trs.append(max(cur["h"] - cur["l"], abs(cur["h"] - prev["c"]), abs(cur["l"] - prev["c"])))
    return sum(trs) / len(trs)


class TrendBot:
    agent = "pattern"

    def __init__(self, name, instrument, channel=20, exit_channel=10, atr_n=14, atr_mult=2.0, long_only=False):
        self.name, self.instrument = name, instrument
        self.channel, self.exit_channel, self.atr_n, self.atr_mult = channel, exit_channel, atr_n, atr_mult
        self.long_only = long_only

    def _limits(self, conn, account_id):
        risk = conn.execute("SELECT risk_per_trade_pct FROM limits WHERE account_id = ? ORDER BY id DESC LIMIT 1",
                            (account_id,)).fetchone()[0]
        cap = conn.execute("SELECT max_contracts FROM instrument_limits WHERE account_id = ? AND instrument = ? "
                           "ORDER BY id DESC LIMIT 1", (account_id, self.instrument)).fetchone()
        bal = conn.execute("SELECT COALESCE(SUM(amount_cents),0) FROM entries WHERE account_id = ?",
                           (account_id,)).fetchone()[0]
        return risk, (cap[0] if cap else 0), bal

    def propose(self, conn, account_id, feed, notes_dir=None):
        hist = feed.history(self.instrument)
        need = max(self.channel, self.exit_channel, self.atr_n) + 2
        if len(hist) < need:
            return None
        cur, prior = hist[-1], hist[:-1]
        hi = max(b["h"] for b in prior[-self.channel:])
        lo = min(b["l"] for b in prior[-self.channel:])
        ex_hi = max(b["h"] for b in prior[-self.exit_channel:])
        ex_lo = min(b["l"] for b in prior[-self.exit_channel:])
        net, _ = pb.position_state(conn, account_id, self.instrument)
        action = side = None
        if net > 0 and cur["c"] < ex_lo:
            action, side = "exit", "sell"
        elif net < 0 and cur["c"] > ex_hi:
            action, side = "exit", "buy"
        elif net == 0 and cur["c"] > hi:
            action, side = "enter", "buy"
        elif net == 0 and cur["c"] < lo and not self.long_only:
            action, side = "enter", "sell"
        if action is None:
            return None
        uid = f"{self.name}-{account_id}-{self.instrument}-{cur['ts']}-{action}"
        spec = ins.spec(self.instrument)
        fractional = None
        qty = abs(net)
        if action == "enter":
            atr = _atr(hist, self.atr_n)
            stop_dist = self.atr_mult * atr
            stop = cur["c"] - stop_dist if side == "buy" else cur["c"] + stop_dist
            risk_pct, cap, bal = self._limits(conn, account_id)
            per_contract = stop_dist * spec["point_value"] * 100 + 2 * spec["fee_cents"]
            if stop_dist <= 0 or per_contract <= 0:
                conn.execute("INSERT INTO log_events (ts, account_id, actor, kind, reasoning) VALUES (?,?,?,?,?)",
                             (cur["ts"], account_id, self.name, "no_trade",
                              "signal skipped: zero volatility (ATR is 0); no valid stop can be set"))
                conn.commit()
                return None
            if spec.get("fractional"):
                fractional = fractional_sizing.entry_size(
                    conn, account_id, self.name, self.instrument, cur, stop, spec, risk_pct, cap, bal, side)
                if fractional is None:
                    return None
                qty, stop, per_contract = fractional["quantity"], fractional["stop"], fractional["per_unit"]
            else:
                qty = min(math.floor(bal * risk_pct / 100 * 0.9 / per_contract), cap)   # 10% below the breaker's limit
            if qty < spec.get("step", 1):
                conn.execute("INSERT INTO log_events (ts, account_id, actor, kind, reasoning, detail) VALUES (?,?,?,?,?,?)",
                             (cur["ts"], account_id, self.name, "no_trade",
                              "signal skipped: one contract risks more than the per-trade limit",
                              json.dumps(dict(stop_distance=round(stop_dist, 2), per_contract_risk_cents=int(per_contract),
                                              risk_budget_cents=int(bal * risk_pct / 100)))))
                conn.commit()
                return None
        notes_text, note_ids = ("", [])
        if notes_dir and os.path.isdir(notes_dir):
            notes_text, note_ids = kn.notes_for_prompt(conn, notes_dir, self.agent, account_id=account_id,
                                                       decision_ref=uid, max_chars=800)
        tag = f" notes shown: {','.join(note_ids)}." if note_ids else ""
        if action == "exit":
            return dict(order_uid=uid, account_id=account_id, proposed_by=self.name, instrument=self.instrument,
                        side=side, quantity=qty, entry_price=cur["c"], stop_price=None, leverage=None,
                        margin_per_unit_cents=0, risk_cents=0,
                        reasoning=f"exit: close crossed {self.exit_channel}-bar channel.{tag}")
        return dict(order_uid=uid, account_id=account_id, proposed_by=self.name, instrument=self.instrument,
                    side=side, quantity=qty, entry_price=cur["c"], stop_price=stop if fractional else round(stop, 2), leverage=None,
                    margin_per_unit_cents=fractional["margin"] if fractional else spec["margin_cents"],
                    risk_cents=math.ceil(qty * per_contract) if fractional else int(round(qty * per_contract)),
                    reasoning=f"entry: close broke {self.channel}-bar channel; stop {self.atr_mult} ATR.{tag}")


def _ema(values, period):
    """Causal EMA, seeded from the first available close."""
    value = values[0]
    alpha = 2 / (period + 1)
    for close in values[1:]:
        value += alpha * (close - value)
    return value


class PullbackBot(TrendBot):
    """Baseline EMA pullback proposal generator, not evidence of an edge."""

    def __init__(self, name, instrument, fast_ema=10, slow_ema=40, atr_n=14,
                 entry_atr_mult=1.0, stop_atr_mult=1.0, long_only=False):
        if any(isinstance(n, bool) or not isinstance(n, int) or n < 1
               for n in (fast_ema, slow_ema, atr_n)) or fast_ema >= slow_ema:
            raise ValueError("EMA/ATR periods must be positive integers with fast_ema < slow_ema")
        if any(not math.isfinite(v) or v <= 0 for v in (entry_atr_mult, stop_atr_mult)):
            raise ValueError("ATR multipliers must be positive and finite")
        self.name, self.instrument = name, instrument
        self.fast_ema, self.slow_ema, self.atr_n = fast_ema, slow_ema, atr_n
        self.entry_atr_mult, self.stop_atr_mult, self.long_only = entry_atr_mult, stop_atr_mult, long_only

    def propose(self, conn, account_id, feed, notes_dir=None):
        hist = feed.history(self.instrument)
        if len(hist) < max(self.slow_ema, self.atr_n) + 2:
            return None
        cur = hist[-1]
        closes = [bar["c"] for bar in hist]
        fast, slow = _ema(closes, self.fast_ema), _ema(closes, self.slow_ema)
        atr = _atr(hist, self.atr_n)
        net, _ = pb.position_state(conn, account_id, self.instrument)
        action = side = None
        if net > 0 and cur["c"] > fast:
            action, side = "exit", "sell"
        elif net < 0 and cur["c"] < fast:
            action, side = "exit", "buy"
        elif net == 0 and fast > slow and cur["c"] < fast - self.entry_atr_mult * atr:
            action, side = "enter", "buy"
        elif net == 0 and fast < slow and cur["c"] > fast + self.entry_atr_mult * atr and not self.long_only:
            action, side = "enter", "sell"
        if action is None:
            return None
        uid = f"{self.name}-{account_id}-{self.instrument}-{cur['ts']}-{action}"
        qty = abs(net)
        spec = ins.spec(self.instrument)
        fractional = None
        if action == "enter":
            stop_dist = self.stop_atr_mult * atr
            per_contract = stop_dist * spec["point_value"] * 100 + 2 * spec["fee_cents"]
            if stop_dist <= 0 or per_contract <= 0:
                conn.execute("INSERT INTO log_events (ts, account_id, actor, kind, reasoning) VALUES (?,?,?,?,?)",
                             (cur["ts"], account_id, self.name, "no_trade",
                              "signal skipped: zero volatility (ATR is 0); no valid stop can be set"))
                conn.commit()
                return None
            risk_pct, cap, bal = self._limits(conn, account_id)
            stop = cur["c"] - stop_dist if side == "buy" else cur["c"] + stop_dist
            if spec.get("fractional"):
                fractional = fractional_sizing.entry_size(
                    conn, account_id, self.name, self.instrument, cur, stop, spec, risk_pct, cap, bal, side)
                if fractional is None:
                    return None
                qty, stop, per_contract = fractional["quantity"], fractional["stop"], fractional["per_unit"]
            else:
                qty = min(math.floor(bal * risk_pct / 100 * 0.9 / per_contract), cap)
            if qty < spec.get("step", 1):
                conn.execute("INSERT INTO log_events (ts, account_id, actor, kind, reasoning, detail) VALUES (?,?,?,?,?,?)",
                             (cur["ts"], account_id, self.name, "no_trade",
                              "signal skipped: one contract risks more than the per-trade limit",
                              json.dumps(dict(stop_distance=round(stop_dist, 2),
                                              per_contract_risk_cents=int(per_contract),
                                              risk_budget_cents=int(bal * risk_pct / 100)))))
                conn.commit()
                return None
        note_ids = []
        if notes_dir and os.path.isdir(notes_dir):
            _, note_ids = kn.notes_for_prompt(conn, notes_dir, self.agent, account_id=account_id,
                                              decision_ref=uid, max_chars=800)
        tag = f" notes shown: {','.join(note_ids)}." if note_ids else ""
        if action == "exit":
            return dict(order_uid=uid, account_id=account_id, proposed_by=self.name, instrument=self.instrument,
                        side=side, quantity=qty, entry_price=cur["c"], stop_price=None, leverage=None,
                        margin_per_unit_cents=0, risk_cents=0,
                        reasoning=f"exit: close reverted through fast EMA.{tag}")
        return dict(order_uid=uid, account_id=account_id, proposed_by=self.name, instrument=self.instrument,
                    side=side, quantity=qty, entry_price=cur["c"], stop_price=stop if fractional else round(stop, 2), leverage=None,
                    margin_per_unit_cents=fractional["margin"] if fractional else spec["margin_cents"],
                    risk_cents=math.ceil(qty * per_contract) if fractional else int(round(qty * per_contract)),
                    reasoning=f"entry: EMA trend pullback; stop {self.stop_atr_mult} ATR.{tag}")
