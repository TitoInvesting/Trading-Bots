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
