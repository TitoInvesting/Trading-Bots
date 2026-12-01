"""The runner (2026-11-16): ONE background process that runs the bots, the paper broker and the watchdog.

Rules from open_items.md that are built here:
  * Always starts PAUSED (system-wide pause written by 'runner'); only Tito resumes, from the dashboard.
  * Heartbeat file rewritten every cycle; check_heartbeat() raises an alert when it goes stale.
  * Every proposal goes through circuit_breaker.evaluate; nothing reaches the broker any other way.
  * One bad cycle never kills the process: errors become log events and alerts.
  * Order ids are built from bar timestamps, so a restart cannot place the same order twice.
Not built yet: live broker, phone delivery of alerts (pass notify=), reconciliation against a real broker.
"""
import json
import os
import signal
import time

import alerts as al
import circuit_breaker as cb
import ledger_chain as lc
import lucid_rules as lr
import paper_broker as pb
import scorecards as sc
import watchdog as wd


class Runner:
    def __init__(self, conn, feed, assignments, notes_dir=None, heartbeat_path="heartbeat.json", notify=None,
                 fill_at="close", trade_from=None):
        """assignments: list of (account_id, [bots]).
        fill_at: "close" (fill at the signal bar's close) or "next_open" (fill at the next bar's open: more realistic).
        trade_from: bars before this timestamp are warm-up only (bots stay quiet); used by backtests."""
        self.conn, self.feed, self.assignments = conn, feed, assignments
        self.notes_dir, self.heartbeat_path, self.notify = notes_dir, heartbeat_path, notify
        self.fill_at, self.trade_from, self.pending = fill_at, trade_from, []
        self.cycles, self.last_error, self._stop, self._score_day = 0, None, False, None

    # ---- startup / heartbeat -----------------------------------------------------
    def startup(self, now=None):
        now = now or lc.utc_now()
        self.conn.execute("INSERT INTO instructions (ts, account_id, kind, payload, issued_by) VALUES (?,?,?,?,?)",
                          (now, None, "pause", json.dumps({"reason": "restart_paused"}), "runner"))
        self.conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning) VALUES (?,?,?,?)",
                          (now, "runner", "config_change", "runner started: system paused until Tito resumes"))
        self.conn.commit()

    def paused(self):
        return cb._latest_instruction(self.conn, None, ("pause", "resume")) == "pause"

    def write_heartbeat(self):
        data = dict(ts=lc.utc_now(), cycles=self.cycles, paused=self.paused(), last_error=self.last_error)
        tmp = self.heartbeat_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, self.heartbeat_path)           # atomic: a reader never sees half a file

    # ---- one cycle ---------------------------------------------------------------
    def cycle(self):
        try:
            report = self._cycle()
            self.last_error = None
        except Exception as exc:                        # never let one cycle kill the service
            self.last_error = repr(exc)
            if self.conn.in_transaction:
                self.conn.rollback()
            report = dict(error=self.last_error)
            self.conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning) VALUES (?,?,?,?)",
                              (lc.utc_now(), "runner", "error", self.last_error))
            self.conn.commit()
            al.raise_alert(self.conn, source="runner", severity="attention", title="cycle failed",
                           detail=self.last_error, notify=self.notify)
        self.cycles += 1
        self.write_heartbeat()
        return report

    def _cycle(self):
        advanced = self.feed.advance()
        report = dict(advanced=advanced, orders=[], stops=[], watchdog=[])
        if not advanced:
            return report
        now = self.feed.now_ts()
        if self._score_day is not None and now[:10] != self._score_day:
            sc.snapshot(self.conn, now=now)                # scorecards once per day, when the day changes
        self._score_day = now[:10]
        for order_id, side, inst in self.pending:            # orders approved on the previous bar fill at this open
            bar = self.feed.last(inst)
            report.setdefault("fills", []).append(pb.execute(self.conn, order_id, pb.fill_price(side, bar["o"], inst, bar=bar), now))
        self.pending = []
        for acct, bots in self.assignments:
            bars = {i: self.feed.last(i) for i in self.feed.instruments()}
            report["stops"] += pb.check_stops(self.conn, acct, bars, now)
            open_pnl = pb.open_pnl_cents(self.conn, acct, {i: b["c"] for i, b in bars.items()})
            acct_wd = [wd.check_open_loss(self.conn, acct, open_pnl, now)]
            lucid_w = None
            if lr.rules(self.conn, acct) is not None:
                lucid_w = wd.check_lucid(self.conn, acct, open_pnl, now)
                acct_wd.append(lucid_w)
            report["watchdog"].extend(acct_wd)
            for w in acct_wd:
                if w.get("paused_now"):
                    why = w.get("reason") or (", ".join(w.get("reasons") or []) or "unknown")
                    al.raise_alert(self.conn, source="watchdog", severity="urgent",
                                   title=f"Account {acct} paused: {why}",
                                   detail=f"open P&L {open_pnl} cents", dedupe_key=f"watchdog-{acct}-{why}",
                                   quiet_hours=1, now=now, notify=self.notify)
            if lucid_w and lucid_w.get("flatten_now"):
                why_flat = ", ".join(lucid_w.get("reasons") or ["lucid_rule"])
                flattens = pb.flatten_all(self.conn, acct, bars, now, reason=f"lucid flatten: {why_flat}")
                report.setdefault("flattens", []).extend(flattens)
                for f in flattens:
                    if f.get("refused"):
                        al.raise_alert(self.conn, source="watchdog", severity="urgent",
                                       title=f"Account {acct} could NOT flatten {f['instrument']}",
                                       detail=f"{why_flat}; refused: {f['refused']}",
                                       dedupe_key=f"flatten-fail-{acct}-{f['instrument']}",
                                       quiet_hours=1, now=now, notify=self.notify)
            if lucid_w is None:
                bal = self.conn.execute("SELECT COALESCE(SUM(amount_cents),0) FROM entries WHERE account_id = ?",
                                        (acct,)).fetchone()[0]
                self.conn.execute("INSERT INTO equity_marks (ts, account_id, open_pnl_cents, balance_cents, equity_cents) "
                                  "VALUES (?,?,?,?,?)", (now, acct, open_pnl, bal, bal + open_pnl))
                self.conn.commit()
            if lucid_w and lucid_w.get("flatten_now"):
                continue
            flat = not self.conn.execute("SELECT 1 FROM open_positions WHERE account_id = ?", (acct,)).fetchone()
            if flat and (self.paused() or cb._latest_instruction(self.conn, acct, ("pause", "resume")) == "pause"):
                continue                                # paused and nothing to exit: bots stay quiet
            if self.trade_from and now < self.trade_from:
                continue                                    # warm-up bars: look, don't trade
            for bot in bots:
                proposal = bot.propose(self.conn, acct, self.feed, self.notes_dir)
                if proposal is None:
                    continue
                res = cb.evaluate(self.conn, proposal, now=now)
                item = dict(uid=proposal["order_uid"], decision=res["decision"], reasons=res["reasons"])
                if res["decision"] == "approved":
                    side, inst = proposal["side"], proposal["instrument"]
                    if self.fill_at == "next_open":
                        self.pending.append((res["order_id"], side, inst))
                    else:
                        px = pb.fill_price(side, self.feed.last(inst)["c"], inst, bar=self.feed.last(inst))
                        item["fill"] = pb.execute(self.conn, res["order_id"], px, now)
                report["orders"].append(item)
        return report

    # ---- long-running loop -------------------------------------------------------
    def run_forever(self, interval_seconds=60):
        signal.signal(signal.SIGTERM, lambda *a: setattr(self, "_stop", True))
        signal.signal(signal.SIGINT, lambda *a: setattr(self, "_stop", True))
        self.startup()
        while not self._stop:
            self.cycle()
            for _ in range(int(interval_seconds * 10)):
                if self._stop:
                    break
                time.sleep(0.1)


def check_heartbeat(conn, path, max_age_seconds=180, now=None, notify=None):
    """Run this from a SEPARATE process or monitor. Raises an urgent alert if the heartbeat is stale or missing."""
    now = now or lc.utc_now()
    try:
        with open(path) as f:
            beat = json.load(f)
        age = (time_of(now) - time_of(beat["ts"]))
    except Exception:
        age = None
    if age is None or age > max_age_seconds:
        al.raise_alert(conn, source="heartbeat", severity="urgent", title="runner heartbeat missing or stale",
                       detail=f"age_seconds={age}", dedupe_key="heartbeat", quiet_hours=1, now=now, notify=notify)
        return False, age
    return True, age


def time_of(ts):
    from datetime import datetime, timezone
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
