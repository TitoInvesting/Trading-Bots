"""Create the database and a paper account (2026-11-16). The numbers are PLACEHOLDERS for a 50K-style
prop account; replace with the firm's real rules (prop_accounts.add_prop_account) before Lucid paper/eval use."""
import os

import instruments as ins
import ledger_chain as lc

HERE = os.path.dirname(os.path.abspath(__file__))
NOW = lambda: lc.utc_now()


def init_db(path):
    conn = lc.open_db(path)
    if getattr(conn, "backend", None) == "postgres":
        import postgres_storage
        try:
            postgres_storage.check_schema(conn)
            return conn
        except BaseException:
            conn.close()
            raise
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'accounts'").fetchone():
        with open(os.path.join(HERE, "ledger_schema.sql")) as f:
            conn.executescript(f.read())
    conn.execute("PRAGMA journal_mode = WAL")
    # Refresh derived accounting for existing ledgers without rewriting any entries.
    conn.execute("DROP VIEW IF EXISTS prop_net_result")
    conn.execute("""CREATE VIEW prop_net_result AS
        SELECT account_id,
               SUM(CASE WHEN entry_type='payout' THEN -amount_cents ELSE 0 END) AS payouts_cents,
               SUM(CASE WHEN entry_type='eval_fee' THEN amount_cents ELSE 0 END) AS fees_cents,
               SUM(CASE WHEN entry_type='payout' THEN -amount_cents
                        WHEN entry_type='eval_fee' THEN amount_cents ELSE 0 END) AS net_cents
        FROM entries GROUP BY account_id""")
    conn.commit()
    return conn


def create_paper_account(conn, name="futures-paper", size_cents=5_000_000, instruments=("MNQ", "MES"),
                         cap=5, risk_per_trade_pct=0.5, daily_loss_pct=2.0, max_drawdown_pct=4.0, now=None):
    now = now or NOW()
    if conn.execute("SELECT id FROM accounts WHERE name = ?", (name,)).fetchone():
        raise ValueError(f"account {name} already exists")
    cur = conn.execute("INSERT INTO accounts (name, market, mode, platform, created_ts) VALUES (?,?,?,?,?)",
                       (name, "futures", "paper", "paper-broker", now))
    acct = cur.lastrowid
    conn.execute("INSERT INTO limits (account_id, effective_ts, budget_cap_cents, risk_per_trade_pct, daily_loss_pct, "
                 "max_drawdown_pct, max_leverage, require_stop, set_by, reason) VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (acct, now, size_cents, risk_per_trade_pct, daily_loss_pct, max_drawdown_pct, 50.0, 1, "user",
                  "PLACEHOLDER limits for paper run"))
    for inst in instruments:
        ins.spec(inst)
        conn.execute("INSERT INTO instrument_limits (account_id, instrument, effective_ts, max_contracts, reason) "
                     "VALUES (?,?,?,?,?)", (acct, inst, now, cap, "PLACEHOLDER cap"))
    conn.commit()
    lc.append_entry(conn, ts=now, account_id=acct, entry_type="deposit", amount_cents=size_cents,
                    reasoning="paper starting balance (not real money)")
    return acct


def _create_market_account(conn, name, market, platform, size_cents, symbols, caps,
                           risk_per_trade_pct, daily_loss_pct, max_drawdown_pct, now):
    import math
    if isinstance(size_cents, bool) or not isinstance(size_cents, int) or size_cents <= 0:
        raise ValueError("size_cents must be a positive integer")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("account needs a name")
    for value in (risk_per_trade_pct, daily_loss_pct, max_drawdown_pct):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 < value <= 100:
            raise ValueError("paper risk percentages must be between 0 and 100")
    if not symbols or any(symbol not in caps for symbol in symbols):
        raise ValueError("unsupported instrument for this paper account")
    if conn.execute("SELECT 1 FROM accounts WHERE name=?", (name,)).fetchone():
        raise ValueError("paper account already exists")
    now = now or NOW()
    with conn:
        cur = conn.execute("INSERT INTO accounts (name,market,mode,platform,created_ts) VALUES (?,?,?,?,?)",
                           (name, market, "paper", platform, now))
        acct = cur.lastrowid
        conn.execute("INSERT INTO limits (account_id,effective_ts,budget_cap_cents,risk_per_trade_pct,"
                     "daily_loss_pct,max_drawdown_pct,max_leverage,require_stop,set_by,reason) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (acct, now, size_cents, risk_per_trade_pct, daily_loss_pct, max_drawdown_pct,
                      1.0, 1, "user", "PLACEHOLDER paper-only market limits"))
        for symbol in dict.fromkeys(symbols):
            ins.spec(symbol)
            conn.execute("INSERT INTO instrument_limits (account_id,instrument,effective_ts,max_contracts,reason) "
                         "VALUES (?,?,?,?,?)",
                         (acct, symbol, now, caps[symbol], "PLACEHOLDER paper-only unit cap"))
    lc.append_entry(conn, ts=now, account_id=acct, entry_type="deposit", amount_cents=size_cents,
                    reasoning="paper starting balance (not real money)")
    return acct


def create_crypto_paper_account(conn, name="crypto-paper", size_cents=100_000,
                                instruments=("BTC/USD", "ETH/USD", "DOGE/USD", "SOL/USD"),
                                risk_per_trade_pct=1.0, daily_loss_pct=3.0, max_drawdown_pct=15.0, now=None):
    caps = {"BTC/USD": 1.0, "ETH/USD": 10.0, "DOGE/USD": 100_000.0, "SOL/USD": 1_000.0}
    return _create_market_account(conn, name, "crypto", "alpaca-paper", size_cents, tuple(instruments), caps,
                                  risk_per_trade_pct, daily_loss_pct, max_drawdown_pct, now)


def create_forex_paper_account(conn, name="forex-paper", pairs=("EUR_USD",), size_cents=100_000,
                               risk_per_trade_pct=1.0, daily_loss_pct=3.0, max_drawdown_pct=15.0, now=None):
    from live_feeds import FOREX_PAIRS
    return _create_market_account(conn, name, "forex", "oanda-practice", size_cents, tuple(pairs),
                                  dict.fromkeys(FOREX_PAIRS, 100_000.0), risk_per_trade_pct,
                                  daily_loss_pct, max_drawdown_pct, now)
