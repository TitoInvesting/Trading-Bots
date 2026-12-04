"""Entry points (2026-11-16).   python3 service.py init | runner | dashboard | check | demo | backtest FILE | backtest-demo | audit | expansion [FIRM] | cost-stress FILE INST [trend|pullback] | holdout FILE INST NAME | spend [plan|cost] | prompts [list|register|promote] | eval-sim FILE INST | lucid-account NAME SIZE INST=N CHECKED_ON | ntfy-test | official-calendar | pred-report | weekly-digest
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
        client = la.make_client(conn=conn) if provider == "gemini-tiered" else la.make_client()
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
    elif cmd == "eval-sim":
        # python3 service.py eval-sim FILE INSTRUMENT [FEE_DOLLARS]
        # Backtests the default trend bot, then simulates 1,000 Lucid 50K evaluation attempts with ALL rules at once.
        # Rule values are the Lucid 50K Daily numbers in lucid_rules.DAILY_SIZES; confirm them on Lucid's page first.
        import backtest
        import lucid_rules as lr
        import market_data
        import prop_eval_sim as pes
        bars, bad = market_data.load_bars_auto(sys.argv[2], sys.argv[3])
        trips = backtest.run_backtest(bars, dict(channel=20, exit_channel=10, atr_n=14, atr_mult=2.0))["trips"]
        s = lr.DAILY_SIZES[50_000]
        fee = int(round(float(sys.argv[4]) * 100)) if len(sys.argv) > 4 else None
        try:
            res = pes.simulate(trips, target_cents=s["target"] * 100, mll_cents=s["mll"] * 100,
                               dll_cents=s["dll"] * 100, fee_cents=fee)
            print("\n".join(pes.lines(res)))
        except ValueError as exc:
            print("REFUSED:", exc)
    elif cmd == "holdout":
        # python3 service.py holdout FILE INSTRUMENT NAME   (ONE look per strategy name; every look raises the bar)
        import backtest
        import market_data
        bars, bad = market_data.load_bars_auto(sys.argv[2], sys.argv[3])
        conn = sp.init_db(DB)
        try:
            res = backtest.holdout_test(conn, bars, dict(channel=20, exit_channel=10, atr_n=14, atr_mult=2.0), sys.argv[4])
            print("\n".join(backtest.holdout_lines(res, sys.argv[4])))
        except backtest.HoldoutAlreadyUsed as exc:
            print("REFUSED:", exc)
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
