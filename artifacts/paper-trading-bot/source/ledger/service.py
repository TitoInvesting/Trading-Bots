"""Entry points (2026-11-16).   python3 service.py init | runner | paper-runner | crypto-runner | weather-scan | dashboard | check | demo | backtest FILE | backtest-demo | audit | expansion [FIRM] | cost-stress FILE INST [trend|pullback] | holdout FILE INST NAME [trend|pullback] | spend [plan|cost] | prompts [list|register|promote] | eval-sim FILE INST [FEE_DOLLARS] [trend|pullback] | lucid-account NAME SIZE INST=N CHECKED_ON | ntfy-test | official-calendar | pred-report | weekly-digest | databento-cost DATABENTO_SYM SCHEMA START END | databento-fetch INST DATABENTO_SYM SCHEMA START END OUT_CSV [RESAMPLE_MIN] [MAX_USD] | resample-csv IN_CSV INST MINUTES OUT_CSV
Config comes from environment variables (put secrets in the host's secrets manager, never in files):
  Paper setup: init-crypto | init-forex [PAIRS_COMMA_SEP]
  Read-only data: fetch-crypto [TIMEFRAME] [LIMIT] | fetch-forex [PAIRS_COMMA_SEP] [GRANULARITY] [COUNT]
  LEDGER_DB (default ./ledger.db)  NOTES_DIR (default ./research_notes)  HEARTBEAT (default ./heartbeat.json)
  BARS_CSV (csv: instrument,ts,o,h,l,c)  RUN_INTERVAL seconds (default 60)  DASH_TOKEN  DASH_SECRET  DASH_TOTP_SECRET (two-step login; make one with: totp-new)  PORT
Without BARS_CSV the runner refuses to start: there is no live data feed yet, and synthetic bars must not be
mistaken for the market. Use `python3 service.py demo` for a clearly labeled synthetic run.
"""
import os
import sys

import bots
import market_data as md
import runner as rn
import setup_paper as sp

DB = os.environ.get("LEDGER_DB", "ledger.db")
NOTES = os.environ.get("NOTES_DIR", "research_notes")
HB = os.environ.get("HEARTBEAT", "heartbeat.json")


def _wrap(bot, conn=None):
    """LLM_REVIEW=1 puts the model reviewer in front of each rule bot. LLM_PROVIDER picks the service (default anthropic, which needs ANTHROPIC_API_KEY); caps and prices in llm_agent.py."""
    if os.environ.get("LLM_REVIEW") != "1":
        return bot
    import llm_agent as la
    try:
        provider = (os.environ.get("LLM_PROVIDER") or "anthropic").strip().lower()
        if provider == "gemini-tiered":
            paid_client = (
                la.GeminiClient(
                    model=os.environ.get("GEMINI_PAID_MODEL", "gemini-4-neon"),
                    api_key_env="GEMINI_PAID_API_KEY",
                    tier="neon-paid",
                )
                if os.environ.get("GEMINI_PAID_API_KEY")
                else None
            )
            cap_cents = int(os.environ.get("GEMINI_MONTHLY_PAID_CAP_CENTS", "900"))
            client = la.make_client(conn=conn, paid_client=paid_client, monthly_paid_cap_cents=cap_cents)
        else:
            client = la.make_client()
    except Exception as e:
        print("LLM review requested but unavailable:", e, "- entries will be skipped, not auto-approved")
        client = None
    return la.LLMReviewBot(bot, client, data_root=os.environ.get("DATA_ROOT"))


def build_runner(conn, bars_by_inst, interval_note=""):
    feed = md.ReplayFeed(bars_by_inst)
    assignments = []
    for (aid,) in conn.execute("SELECT id FROM accounts WHERE mode IN ('paper','prop_sim') ORDER BY id").fetchall():
        assignments.append((aid, [_wrap(bots.TrendBot(f"trend-{i.lower()}", i), conn) for i in feed.instruments()
                                  if conn.execute("SELECT 1 FROM instrument_limits WHERE account_id = ? AND instrument = ?",
                                                  (aid, i)).fetchone()]))
    import notify_ntfy
    return rn.Runner(conn, feed, assignments, notes_dir=NOTES, heartbeat_path=HB, notify=notify_ntfy.make_notifier())


def _make_strategy_bot(kind, instrument, *, long_only=False, conn=None):
    kind = (kind or "pullback").strip().lower()
    if kind == "pullback":
        bot = bots.PullbackBot(f"pullback-{instrument.lower()}", instrument, long_only=long_only)
    elif kind == "trend":
        bot = bots.TrendBot(f"trend-{instrument.lower()}", instrument, long_only=long_only)
    else:
        raise ValueError(f"unsupported bot type '{kind}' (expected 'trend' or 'pullback')")
    return _wrap(bot, conn)


def _parse_crypto_symbols(raw):
    import expansion_markets
    items = raw.split(",") if isinstance(raw, str) else list(raw)
    canonical = []
    for item in items:
        name = item.strip().upper() if isinstance(item, str) else ""
        if not name:
            continue
        base = name.removesuffix("/USD")
        if base not in expansion_markets.ALLOWED_CRYPTO or name not in (base, base + "/USD"):
            raise ValueError(f"crypto symbol '{name}' is not allowed")
        sym = base + "/USD"
        if sym not in canonical:
            canonical.append(sym)
    if not canonical:
        raise ValueError("at least one allowed crypto symbol is required")
    return tuple(canonical)


def _parse_futures_symbols(raw):
    import instruments as ins
    items = raw.split(",") if isinstance(raw, str) else list(raw)
    canonical = []
    for item in items:
        name = item.strip().upper() if isinstance(item, str) else ""
        if not name:
            continue
        spec = ins.spec(name)
        if spec.get("fractional"):
            raise ValueError(f"'{name}' is not a CME futures instrument")
        if name not in canonical:
            canonical.append(name)
    if not canonical:
        raise ValueError("at least one futures instrument is required")
    return tuple(canonical)


def _weather_ai_client():
    if os.environ.get("WEATHER_AI_REVIEW") != "1" or not os.environ.get("GEMINI_FREE_API_KEY"):
        return None
    import llm_agent
    return llm_agent.GeminiClient(model="gemini-4-hydrogen", api_key_env="GEMINI_FREE_API_KEY")


class UnifiedPaperRunner:
    """Single-writer background runner stepping both Futures and Crypto paper feeds under one heartbeat."""

    def __init__(self, conn, runners, *, heartbeat_path=HB, notify=None,
                 weather_interval_seconds=1800, weather_clock=None, weather_runner=None):
        if not runners:
            raise ValueError("UnifiedPaperRunner requires at least one sub-runner")
        import time
        self.conn = conn
        self.runners = dict(runners)
        self.heartbeat_path = heartbeat_path
        self.notify = notify
        self.weather_interval_seconds = float(weather_interval_seconds)
        self._weather_clock = weather_clock or time.monotonic
        self._weather_runner = weather_runner
        self._last_weather_mono = None
        self.cycles = 0
        self.last_error = None
        self._stop = False

    def startup(self, now=None):
        import json
        import ledger_chain as lc
        now = now or lc.utc_now()
        self.conn.execute("INSERT INTO instructions (ts, account_id, kind, payload, issued_by) VALUES (?,?,?,?,?)",
                          (now, None, "pause", json.dumps({"reason": "restart_paused"}), "runner"))
        self.conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning) VALUES (?,?,?,?)",
                          (now, "runner", "config_change", "paper-runner started: system paused until Tito resumes"))
        self.conn.commit()

    def paused(self):
        import circuit_breaker as cb
        return cb._latest_instruction(self.conn, None, ("pause", "resume")) == "pause"

    def _safe_paused(self):
        try:
            if hasattr(self, "_ensure_conn"):
                self._ensure_conn()
            return self.paused()
        except Exception:
            try:
                new_conn = sp.init_db(DB)
                self.conn = new_conn
                for sub in self.runners.values():
                    sub.conn = new_conn
                    if hasattr(sub, "feed") and getattr(sub.feed, "conn", None) is not None:
                        sub.feed.conn = new_conn
                    for _, acct_bots in getattr(sub, "assignments", []):
                        for b in acct_bots:
                            if hasattr(b, "client") and getattr(b.client, "conn", None) is not None:
                                b.client.conn = new_conn
                return self.paused()
            except Exception:
                return True

    def write_heartbeat(self):
        import json
        import ledger_chain as lc
        data = dict(
            ts=lc.utc_now(),
            cycles=self.cycles,
            paused=self._safe_paused(),
            last_error=self.last_error,
            runners=list(self.runners.keys()),
        )
        parent = os.path.dirname(str(self.heartbeat_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = str(self.heartbeat_path) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, self.heartbeat_path)
    def _ensure_conn(self):
        try:
            self.conn.execute("SELECT 1").fetchone()
            if getattr(self.conn, "in_transaction", False):
                self.conn.rollback()
            return
        except Exception:
            pass
        try:
            self.conn.close()
        except Exception:
            pass
        new_conn = sp.init_db(DB)
        self.conn = new_conn
        for sub in self.runners.values():
            sub.conn = new_conn
            if hasattr(sub, "feed") and getattr(sub.feed, "conn", None) is not None:
                sub.feed.conn = new_conn
            for _, acct_bots in getattr(sub, "assignments", []):
                for b in acct_bots:
                    if hasattr(b, "client") and getattr(b.client, "conn", None) is not None:
                        b.client.conn = new_conn
    def cycle(self):
        import alerts as al
        import ledger_chain as lc
        self._ensure_conn()
        results = {}
        cycle_errors = []
        for name, sub in self.runners.items():
            try:
                results[name] = sub._cycle()
                sub.last_error = None
            except Exception as exc:
                err = f"{name}: {exc!r}"
                sub.last_error = err
                cycle_errors.append(err)
                if getattr(self.conn, "in_transaction", False):
                    self.conn.rollback()
                self.conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning) VALUES (?,?,?,?)",
                                  (lc.utc_now(), "runner", "error", err))
                self.conn.commit()
                al.raise_alert(self.conn, source="runner", severity="attention",
                               title=f"{name} cycle failed", detail=err, notify=self.notify)
                results[name] = {"error": err}
            sub.cycles += 1
        # Throttled autonomous Polymarket Weather research (isolated from Futures/Crypto).
        now_mono = self._weather_clock()
        if self._last_weather_mono is None or (now_mono - self._last_weather_mono) >= self.weather_interval_seconds:
            self._last_weather_mono = now_mono
            try:
                import weather_research
                if self._weather_runner is not None:
                    results["weather"] = self._weather_runner(self.conn)
                elif weather_research.list_weather_cities(self.conn, active_only=True):
                    results["weather"] = weather_research.run_weather_cycle(
                        self.conn, ai_client=_weather_ai_client(), force=False, max_event_stake_cents=1000
                    )
            except Exception as exc:
                err = f"weather: {exc!r}"
                cycle_errors.append(err)
                if getattr(self.conn, "in_transaction", False):
                    self.conn.rollback()
                self.conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning) VALUES (?,?,?,?)",
                                  (lc.utc_now(), "runner", "error", err))
                self.conn.commit()
                al.raise_alert(self.conn, source="runner", severity="attention",
                               title="weather research cycle failed", detail=err, notify=self.notify)
                results["weather"] = {"error": err}
        self.last_error = "; ".join(cycle_errors) if cycle_errors else None
        self.cycles += 1
        self.write_heartbeat()
        return {"runners": results, "cycles": self.cycles, "last_error": self.last_error}

    def run_forever(self, interval_seconds=60):
        import signal
        import time
        signal.signal(signal.SIGTERM, lambda *a: setattr(self, "_stop", True))
        signal.signal(signal.SIGINT, lambda *a: setattr(self, "_stop", True))
        self.startup()
        while not self._stop:
            try:
                self.cycle()
            except Exception as exc:
                self.last_error = f"cycle_unhandled: {exc!r}"
                print(f"[paper-runner] recovered from cycle error: {exc!r}", file=sys.stderr, flush=True)
            for _ in range(max(1, int(float(interval_seconds) * 10))):
                if self._stop:
                    break
                time.sleep(0.1)


def build_paper_runner(
    conn,
    *,
    enable_crypto=None,
    enable_futures=None,
    crypto_symbols=None,
    crypto_bot=None,
    futures_symbols=None,
    futures_bot=None,
    futures_resample_min=None,
    crypto_fetch_fn=None,
    databento_opener=None,
    databento_api_key=None,
    databento_fetch_interval=1800,
    databento_clock=None,
    notes_dir=None,
    heartbeat_path=None,
    notify=None,
):
    """Build a paper-only UnifiedPaperRunner for Futures (Databento) and/or Crypto (Alpaca).

    NEVER places external orders; refuses any live account and refuses to start with no data keys.
    """
    import databento_feed
    import live_feeds
    import notify_ntfy

    has_alpaca = bool(os.environ.get("ALPACA_CRYPTO_API_KEY") and os.environ.get("ALPACA_CRYPTO_SECRET_KEY"))
    has_databento = bool(databento_api_key or os.environ.get("DATABENTO_API_KEY"))

    if enable_crypto is None:
        env_c = os.environ.get("ENABLE_CRYPTO_PAPER")
        enable_crypto = (env_c.strip() == "1") if env_c is not None else (has_alpaca or crypto_fetch_fn is not None)
    if enable_futures is None:
        env_f = os.environ.get("ENABLE_FUTURES_PAPER")
        enable_futures = (env_f.strip() == "1") if env_f is not None else (has_databento or databento_opener is not None)

    if not enable_crypto and not enable_futures:
        raise RuntimeError(
            "Refusing to start paper-runner: neither Alpaca Crypto keys nor DATABENTO_API_KEY are configured"
        )
    if enable_crypto and crypto_fetch_fn is None and not has_alpaca:
        raise RuntimeError(
            "Refusing to start crypto paper runner: ALPACA_CRYPTO_API_KEY and ALPACA_CRYPTO_SECRET_KEY are required"
        )
    if enable_futures and databento_opener is None and not has_databento:
        raise RuntimeError(
            "Refusing to start futures paper runner: DATABENTO_API_KEY is required"
        )

    notes = NOTES if notes_dir is None else notes_dir
    hb = HB if heartbeat_path is None else heartbeat_path
    notifier = notify_ntfy.make_notifier() if notify is None else notify
    runners = {}

    if enable_crypto:
        live_crypto = conn.execute("SELECT id, name FROM accounts WHERE market = 'crypto' AND mode = 'live'").fetchone()
        if live_crypto:
            raise RuntimeError(f"Refusing to run paper-runner with live crypto account '{live_crypto[1]}'")
        c_syms = _parse_crypto_symbols(
            crypto_symbols if crypto_symbols is not None
            else os.environ.get("CRYPTO_SYMBOLS", "BTC/USD,ETH/USD,DOGE/USD,SOL/USD")
        )
        c_bot_kind = crypto_bot if crypto_bot is not None else os.environ.get("CRYPTO_BOT", "pullback")
        existing = conn.execute("SELECT id, market, mode FROM accounts WHERE name = ?", ("crypto-paper",)).fetchone()
        if existing:
            if existing[2] == "live":
                raise RuntimeError("Refusing to attach live account 'crypto-paper' to paper-runner")
            if existing[2] not in ("paper", "prop_sim") or existing[1] != "crypto":
                raise RuntimeError("Existing 'crypto-paper' account is not a paper crypto account")
            c_acct = existing[0]
        else:
            c_acct = sp.create_crypto_paper_account(conn, name="crypto-paper", size_cents=100_000, instruments=c_syms)
        fetch_fn = crypto_fetch_fn or (
            lambda syms=c_syms: live_feeds.fetch_alpaca_crypto_bars(syms, timeframe="1Hour", limit=100)
        )
        c_feed = live_feeds.LivePollingFeed(c_syms, fetch_fn, conn=conn, notify=notifier)
        c_bots = [
            _make_strategy_bot(c_bot_kind, sym, long_only=True, conn=conn)
            for sym in c_syms
            if conn.execute(
                "SELECT 1 FROM instrument_limits WHERE account_id = ? AND instrument = ?",
                (c_acct, sym),
            ).fetchone()
        ]
        runners["crypto"] = rn.Runner(conn, c_feed, [(c_acct, c_bots)], notes_dir=notes, heartbeat_path=hb, notify=notifier)

    if enable_futures:
        live_futures = conn.execute("SELECT id, name FROM accounts WHERE market = 'futures' AND mode = 'live'").fetchone()
        if live_futures:
            raise RuntimeError(f"Refusing to run paper-runner with live futures account '{live_futures[1]}'")
        f_syms = _parse_futures_symbols(
            futures_symbols if futures_symbols is not None
            else os.environ.get("FUTURES_SYMBOLS", "MNQ,MES")
        )
        f_bot_kind = futures_bot if futures_bot is not None else os.environ.get("FUTURES_BOT", "pullback")
        f_resample = (
            int(os.environ.get("FUTURES_RESAMPLE_MIN", "30"))
            if futures_resample_min is None
            else int(futures_resample_min)
        )
        f_rows = conn.execute(
            "SELECT id, name, mode FROM accounts WHERE market = 'futures' ORDER BY id"
        ).fetchall()
        f_accts = []
        for aid, name, mode in f_rows:
            if mode == "live":
                raise RuntimeError(f"Refusing to attach live account '{name}' to paper-runner")
            if mode in ("paper", "prop_sim"):
                f_accts.append(aid)
        if not f_accts:
            f_accts = [sp.create_paper_account(conn, name="futures-paper", size_cents=5_000_000, instruments=f_syms)]
        symbols_map = {sym: f"{sym}.c.0" for sym in f_syms}
        f_feed = databento_feed.IncrementalDatabentoFeed(
            conn,
            symbols_map=symbols_map,
            resample_minutes=f_resample,
            fetch_interval_seconds=databento_fetch_interval,
            api_key=databento_api_key,
            opener=databento_opener,
            notify=notifier,
            clock=databento_clock,
        )
        f_assignments = []
        for aid in f_accts:
            acct_bots = [
                _make_strategy_bot(f_bot_kind, sym, long_only=False, conn=conn)
                for sym in f_syms
                if conn.execute(
                    "SELECT 1 FROM instrument_limits WHERE account_id = ? AND instrument = ?",
                    (aid, sym),
                ).fetchone()
            ]
            f_assignments.append((aid, acct_bots))
        runners["futures"] = rn.Runner(conn, f_feed, f_assignments, notes_dir=notes, heartbeat_path=hb, notify=notifier)

    # Final hard safety check on every attached account.
    for sub in runners.values():
        for aid, _ in sub.assignments:
            row = conn.execute("SELECT name, mode FROM accounts WHERE id = ?", (aid,)).fetchone()
            if not row or row[1] == "live" or row[1] not in ("paper", "prop_sim"):
                raise RuntimeError(f"Refusing to attach non-paper account id={aid}")

    return UnifiedPaperRunner(conn, runners, heartbeat_path=hb, notify=notifier)


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd in ("init-crypto", "init-forex"):
        name = "crypto-paper" if cmd == "init-crypto" else "forex-paper"
        pairs = tuple(argv[2].split(",")) if len(argv) > 2 else ("EUR_USD",)
        conn = sp.init_db(DB)
        try:
            existing = conn.execute("SELECT id,market,mode FROM accounts WHERE name=?", (name,)).fetchone()
            if existing:
                if existing[2] != "paper" or existing[1] != ("crypto" if cmd == "init-crypto" else "forex"):
                    raise ValueError("existing account does not match the requested paper market")
                print(name, "already exists, id", existing[0], "(paper only; unchanged)")
            else:
                account = (sp.create_crypto_paper_account(conn) if cmd == "init-crypto"
                           else sp.create_forex_paper_account(conn, pairs=pairs))
                print("created", name, "id", account, "with $1,000 simulated funds; no external orders")
        finally:
            conn.close()
    elif cmd in ("fetch-crypto", "fetch-forex"):
        import data_health
        import live_feeds
        if cmd == "fetch-crypto":
            bars = live_feeds.fetch_alpaca_crypto_bars(
                ("BTC/USD", "ETH/USD", "DOGE/USD", "SOL/USD"),
                timeframe=argv[2] if len(argv) > 2 else "1Hour", limit=int(argv[3]) if len(argv) > 3 else 100)
        else:
            bars = live_feeds.fetch_oanda_forex_bars(
                argv[2].split(",") if len(argv) > 2 else ("EUR_USD",),
                granularity=argv[3] if len(argv) > 3 else "H1", count=int(argv[4]) if len(argv) > 4 else 100)
        for instrument, series in bars.items():
            health = data_health.check_bars(series)
            print(f"{instrument}: {len(series)} bars; latest close {series[-1]['c'] if series else 'none'}; "
                  f"health={'ok' if health['ok'] else 'FAILED'}")
        print("Read-only market data. Zero orders placed.")
    elif cmd in ("storage-status", "sync-status", "db-push", "db-pull"):
        import json
        import postgres_storage
        if not postgres_storage.enabled():
            print("SQLite Preview mode. PostgreSQL is selected explicitly with LEDGER_BACKEND=postgres.")
            if not os.environ.get("DATABASE_URL"):
                print("DATABASE_URL is unset; no PostgreSQL connection attempted.")
            print("Snapshot sync is not used; production writes directly to managed PostgreSQL.")
            return
        if cmd in ("db-push", "db-pull"):
            print("Snapshot push/pull was replaced by direct PostgreSQL storage; no database was copied.")
            return
        conn = sp.init_db(DB)
        if "--require-data" in argv and not conn.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
            conn.close()
            raise RuntimeError("No PostgreSQL accounts found; include the verified development data when publishing")
        conn.close()
        print(json.dumps(postgres_storage.status(DB), sort_keys=True))
    elif cmd == "weekly-digest":
        import ops_tools
        root = os.environ.get("DATA_ROOT")
        print(ops_tools.weekly_digest_from_path(
            DB, reports_dir=os.path.join(root, "reports") if root else None,
            backup_dir=os.environ.get("BACKUP_DIR"))["text"])
    elif cmd == "pred-report":
        import pred_report
        print("\n".join(pred_report.report(DB)))
    elif cmd == "init":
        conn = sp.init_db(DB)
        if not conn.execute("SELECT 1 FROM accounts").fetchone():
            print("created paper account id", sp.create_paper_account(conn))
        print("ledger ready at", DB)
    elif cmd == "runner":
        path = os.environ.get("BARS_CSV")
        if not path:
            sys.exit("BARS_CSV not set: no live feed exists yet (see market_data.py)")
        conn = sp.init_db(DB)
        build_runner(conn, md.load_csv(path)).run_forever(float(os.environ.get("RUN_INTERVAL", "60")))
    elif cmd == "weather-resolve":
        import weather_research
        conn = sp.init_db(DB)
        try:
            resolved = weather_research.auto_resolve_weather_predictions(conn)
        finally:
            conn.close()
        if not resolved:
            print("No settled past weather predictions ready to resolve.")
        for r in resolved:
            print(f"RESOLVED {r['event_id']} ({r['platform']}): {r['winning_outcome']} [{r['official_value']}]")
    elif cmd == "weather-scan":
        import weather_research
        conn = sp.init_db(DB)
        try:
            results = weather_research.run_weather_cycle(conn, ai_client=_weather_ai_client(), force=True)
        finally:
            conn.close()
        if not results:
            print("No active weather cities configured. Add cities on /predictions first.")
        for r in results:
            when_str = r.get("when_to_bet", "n/a")
            close_str = f" (closes {r['close_time']})" if r.get("close_time") else ""
            what_str = (
                f"BET {r['outcome_label']} @ {r['market_ask']*100:.1f}c "
                f"(edge {r['net_edge']:+.1%}, stake ${r['stake_cents']/100:.2f})"
                if r.get("action") == "bet"
                else f"{r.get('action', 'pass').upper()}: {r.get('reason', '')}"
            )
            research_str = (
                f"mean={r['mean_f']}F +/- {r['std_f']}F (NWS={r.get('nws_f')}, "
                f"GFS={r.get('gfs_f')}, ECMWF={r.get('ecmwf_f')}) {r.get('meteorology_note', '')}"
                if r.get("mean_f") is not None
                else "no valid forecast"
            )
            print(f"{r['city_name']} [{r['metric']}] | WHEN: {when_str} PT{close_str} | "
                  f"WHAT: {what_str} | Research: {research_str}")
    elif cmd in ("paper-runner", "crypto-runner"):
        conn = sp.init_db(DB)
        try:
            poll_sec = float(os.environ.get("PAPER_POLL_SECONDS", "60"))
            if cmd == "crypto-runner":
                runner = build_paper_runner(conn, enable_crypto=True, enable_futures=False)
            else:
                runner = build_paper_runner(conn)
            runner.run_forever(poll_sec)
        finally:
            conn.close()
    elif cmd == "demo":
        conn = sp.init_db(DB)
        if not conn.execute("SELECT 1 FROM accounts").fetchone():
            sp.create_paper_account(conn)
        print("SYNTHETIC demo data, not the market")
        r = build_runner(conn, {"MNQ": md.synthetic_bars(400, vol=0.0008, drift=0.0001)})
        r.startup()
        for _ in range(400):
            r.cycle()
        print("done; system is still paused until resumed on the dashboard")
    elif cmd in ("backtest", "backtest-demo"):
        import backtest as bt
        if cmd == "backtest":
            path = argv[2] if len(argv) > 2 else os.environ.get("BARS_CSV")
            if not path:
                sys.exit("usage: python3 service.py backtest bars.csv   (csv: instrument,ts,o,h,l,c)")
            bars, label = md.load_csv(path), path
        else:
            bars, label = {"MNQ": md.synthetic_bars(900, vol=0.0008, seed=12)}, "SYNTHETIC data, not the market"
        n = len(next(iter(bars.values())))
        grid = (bt.grid(channel=[10, 20, 40], exit_channel=[5, 10], atr_n=[14], atr_mult=[2.0, 3.0]) if cmd == "backtest"
                else bt.grid(channel=[10, 20], exit_channel=[5], atr_n=[14], atr_mult=[2.0, 3.0]))
        print("\n".join(bt.report(bars, grid, train_bars=n // 2, test_bars=max(50, n // 8), label=label)))
    elif cmd == "totp-new":
        import totp
        sec = totp.new_secret()
        print("Add this to your authenticator app (type the key in, or open the link on your phone):")
        print("  key:", sec)
        print("  link:", totp.uri(sec))
        print("Then put the key in the host's secrets as DASH_TOTP_SECRET and restart the dashboard. Never commit it.")
    elif cmd == "dashboard":
        from dashboard import create_app
        conn = sp.init_db(DB)
        conn.close()
        create_app(DB, NOTES, HB).run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8080")))
    elif cmd == "official-calendar":
        import official_calendar as oc
        conn = sp.init_db(DB)
        text = oc.fetch_text()
        dates = [d for d in os.environ.get("FOMC_DECISION_DATES", "").split(",") if d.strip()]
        n = oc.load_official(conn, text, dates)
        issues = oc.cross_check(conn)
        print(f"loaded {n} new official event(s); {len(issues)} disagreement(s)")
        for i in issues:
            print(" -", i)
        print("CHECK THE LOADED EVENTS BY EYE: select ts_utc, name, source from news_events where source like 'official-%'")
    elif cmd == "ntfy-test":
        import notify_ntfy
        n = notify_ntfy.make_notifier()
        if n is None:
            sys.exit("NTFY_TOPIC is not set")
        n({"title": "Test from the trading bots", "severity": "attention", "detail": "If you see this, phone alerts work."})
        print("sent (check your phone)")
    elif cmd == "audit":
        import audit
        import dashboard
        conn = sp.init_db(DB)
        last = dashboard._last_backup(os.environ.get("BACKUP_DIR", "backups"))
        ids = audit.run_audit(conn, last_backup_ts=last["made"] if last else None)
        print(f"audit wrote {len(ids)} new note(s): {ids}")
    elif cmd == "spend":
        # python3 service.py spend            show status
        # python3 service.py spend plan BUDGET_DOLLARS YYYY-MM-DD
        # python3 service.py spend cost DOLLARS CATEGORY "what for"
        import spend
        conn = sp.init_db(DB)
        if len(sys.argv) > 2 and sys.argv[2] == "plan":
            spend.set_plan(conn, int(round(float(sys.argv[3]) * 100)), sys.argv[4])
        elif len(sys.argv) > 2 and sys.argv[2] == "cost":
            spend.record_cost(conn, int(round(float(sys.argv[3]) * 100)), sys.argv[5], sys.argv[4])
        print("\n".join(spend.lines(spend.status(conn))))
    elif cmd == "prompts":
        # python3 service.py prompts                         list versions of the llm-review prompt
        # python3 service.py prompts register FILE           add a new version (status: testing)
        # python3 service.py prompts promote N               make version N production (needs a passed eval run)
        # Eval cases are code (see test_prompt_versions.py); run them with prompt_versions.run_evals before promoting.
        import llm_agent
        import prompt_versions as pv
        conn = sp.init_db(DB)
        if len(sys.argv) > 3 and sys.argv[2] == "register":
            print("registered as version", pv.register(conn, llm_agent.PROMPT_NAME, open(sys.argv[3]).read()))
        elif len(sys.argv) > 3 and sys.argv[2] == "promote":
            pv.promote(conn, llm_agent.PROMPT_NAME, int(sys.argv[3]))
        print("\n".join(pv.lines(conn, llm_agent.PROMPT_NAME)))
    elif cmd == "lucid-account":
        # python3 service.py lucid-account NAME 50000 MNQ=40 YYYY-MM-DD
        # Creates a Lucid practice account (mode prop_sim: no real money) with Lucid's Daily numbers from lucid_rules.DAILY_SIZES.
        # The date is the day YOU last read Lucid's rules page; rules older than 30 days are flagged as stale.
        import lucid_rules as lr
        if len(sys.argv) < 6:
            sys.exit("usage: service.py lucid-account NAME SIZE INST=N [INST=N ...] YYYY-MM-DD")
        caps = {kv.split("=")[0]: int(kv.split("=")[1]) for kv in sys.argv[4:-1]}
        conn = sp.init_db(DB)
        aid = lr.add_lucid_account(conn, name=sys.argv[2], size_dollars=int(sys.argv[3]), instrument_caps=caps,
                                   rules_checked_on=sys.argv[-1], mode="prop_sim")
        print("created Lucid practice account id", aid, "(prop_sim, no real money)")
    elif cmd == "databento-cost":
        # python3 service.py databento-cost DATABENTO_SYM SCHEMA START END
        import databento_feed
        if len(argv) != 6:
            sys.exit("usage: python3 service.py databento-cost DATABENTO_SYM SCHEMA START END")
        cost = databento_feed.estimate_cost(argv[2], argv[3], argv[4], argv[5])
        print(f"Estimated Databento cost for {argv[2]} ({argv[3]} {argv[4]}..{argv[5]}): ${cost:.4f} USD")
    elif cmd == "databento-fetch":
        # python3 service.py databento-fetch INST DATABENTO_SYM SCHEMA START END OUT_CSV [RESAMPLE_MIN] [MAX_USD]
        import databento_feed
        if len(argv) not in (8, 9, 10):
            sys.exit("usage: python3 service.py databento-fetch INST DATABENTO_SYM SCHEMA START END OUT_CSV [RESAMPLE_MIN] [MAX_USD]")
        resample_min = None
        if len(argv) >= 9 and argv[8].strip().lower() not in ("", "none", "0", "-"):
            resample_min = int(argv[8])
        max_usd = float(argv[9]) if len(argv) == 10 else 1.00
        conn = sp.init_db(DB)
        try:
            res = databento_feed.fetch_and_save(
                conn,
                instrument=argv[2],
                databento_symbol=argv[3],
                schema=argv[4],
                start=argv[5],
                end=argv[6],
                out_csv=argv[7],
                max_cost_usd=max_usd,
                resample_minutes=resample_min,
            )
        finally:
            conn.close()
        print(f"Downloaded {argv[2]} ({argv[3]} {argv[4]}): cost=${res['cost_usd']:.4f} USD, "
              f"raw_bars={res['raw_bars']}, saved_bars={res['saved_bars']}, "
              f"rolls={len(res['rolls'])}, out={res['out_csv']}")
        for roll in res["rolls"]:
            print(f"  roll {roll['ts']}: {roll['from_id']} -> {roll['to_id']} (delta={roll['delta']:+.4f})")
    elif cmd == "resample-csv":
        # python3 service.py resample-csv IN_CSV INST MINUTES OUT_CSV
        import databento_feed
        if len(argv) != 6:
            sys.exit("usage: python3 service.py resample-csv IN_CSV INST MINUTES OUT_CSV")
        bars, bad = md.load_bars_auto(argv[2], argv[3])
        minutes = int(argv[4])
        resampled = databento_feed.resample_bars(bars[argv[3]], minutes)
        databento_feed.save_bars_csv(argv[5], argv[3], resampled)
        print(f"Resampled {len(bars[argv[3]])} -> {len(resampled)} {argv[3]} bars ({minutes}m) "
              f"to {argv[5]} ({bad} bad rows skipped)")
    elif cmd == "eval-sim":
        # python3 service.py eval-sim FILE INSTRUMENT [FEE_DOLLARS] [trend|pullback]
        # Backtests the chosen bot (default trend), then simulates 1,000 Lucid 50K evaluation attempts with ALL rules at once.
        # Rule values are the Lucid 50K Daily numbers in lucid_rules.DAILY_SIZES; confirm them on Lucid's page first.
        import backtest
        import lucid_rules as lr
        import market_data
        import prop_eval_sim as pes
        if len(argv) not in (4, 5, 6):
            sys.exit("usage: python3 service.py eval-sim FILE INSTRUMENT [FEE_DOLLARS] [trend|pullback]")
        fee, strategy = None, "trend"
        rest = argv[4:]
        if len(rest) == 1:
            if rest[0] in ("trend", "pullback"):
                strategy = rest[0]
            else:
                try:
                    fee = int(round(float(rest[0]) * 100))
                except ValueError:
                    sys.exit("usage: python3 service.py eval-sim FILE INSTRUMENT [FEE_DOLLARS] [trend|pullback]")
        elif len(rest) == 2:
            try:
                fee = int(round(float(rest[0]) * 100))
            except ValueError:
                sys.exit("usage: python3 service.py eval-sim FILE INSTRUMENT [FEE_DOLLARS] [trend|pullback]")
            if rest[1] not in ("trend", "pullback"):
                sys.exit("usage: python3 service.py eval-sim FILE INSTRUMENT [FEE_DOLLARS] [trend|pullback]")
            strategy = rest[1]
        bars, bad = market_data.load_bars_auto(argv[2], argv[3])
        if strategy == "pullback":
            trips = backtest.run_backtest(bars, {}, make_bot=backtest.make_pullback_bot)["trips"]
        else:
            trips = backtest.run_backtest(bars, dict(channel=20, exit_channel=10, atr_n=14, atr_mult=2.0))["trips"]
        s = lr.DAILY_SIZES[50_000]
        try:
            res = pes.simulate(trips, target_cents=s["target"] * 100, mll_cents=s["mll"] * 100,
                               dll_cents=s["dll"] * 100, fee_cents=fee)
            print("\n".join(pes.lines(res)))
        except ValueError as exc:
            print("REFUSED:", exc)
    elif cmd == "holdout":
        # python3 service.py holdout FILE INSTRUMENT NAME [trend|pullback]   (ONE look per strategy name; every look raises the bar)
        import backtest
        import market_data
        if len(argv) not in (5, 6) or (len(argv) == 6 and argv[5] not in ("trend", "pullback")):
            sys.exit("usage: python3 service.py holdout FILE INSTRUMENT NAME [trend|pullback]")
        strategy = argv[5] if len(argv) == 6 else "trend"
        bars, bad = market_data.load_bars_auto(argv[2], argv[3])
        conn = sp.init_db(DB)
        try:
            if strategy == "pullback":
                res = backtest.holdout_test(conn, bars, {}, argv[4], make_bot=backtest.make_pullback_bot)
            else:
                res = backtest.holdout_test(conn, bars, dict(channel=20, exit_channel=10, atr_n=14, atr_mult=2.0), argv[4])
            print("\n".join(backtest.holdout_lines(res, argv[4])))
        except backtest.HoldoutAlreadyUsed as exc:
            print("REFUSED:", exc)
        finally:
            conn.close()
    elif cmd == "cost-stress":
        # python3 service.py cost-stress FILE INSTRUMENT [trend|pullback]
        import backtest
        import market_data
        if len(argv) not in (4, 5) or (len(argv) == 5 and argv[4] not in ("trend", "pullback")):
            sys.exit("usage: python3 service.py cost-stress FILE INSTRUMENT [trend|pullback]")
        strategy = argv[4] if len(argv) == 5 else "trend"
        bars, bad = market_data.load_bars_auto(argv[2], argv[3])
        n = len(bars[argv[3]])
        print(f"{n} bars loaded, {bad} bad rows skipped")
        if strategy == "pullback":
            res = backtest.cost_stress(bars, {}, make_bot=backtest.make_pullback_bot)
        else:
            res = backtest.cost_stress(bars, dict(channel=20, exit_channel=10, atr_n=14, atr_mult=2.0))
        print("\n".join(backtest.cost_stress_lines(res)))
    elif cmd == "expansion":
        import expansion
        import dashboard
        conn = sp.init_db(DB)
        firm = sys.argv[2] if len(sys.argv) > 2 else "Lucid"
        last = dashboard._last_backup(os.environ.get("BACKUP_DIR", "backups"))
        res = expansion.run(conn, firm, last_backup_ts=last["made"] if last else None)
        print("READY to add one more account" if res["ready"] else "NOT YET")
        for t in res["passed"]:
            print("  ok     ", t)
        for t in res["blockers"]:
            print("  BLOCKED", t)
    elif cmd == "check":
        conn = sp.init_db(DB)
        import notify_ntfy
        ok, age = rn.check_heartbeat(conn, HB, notify=notify_ntfy.make_notifier())
        print("heartbeat", "ok" if ok else "STALE", age)
        sys.exit(0 if ok else 1)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
