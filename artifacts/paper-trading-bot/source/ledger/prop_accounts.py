"""Adding prop firm accounts safely (2026-11-14).

Flow: (1) record the firm's rules with set_firm_rules, (2) add each account with
add_prop_account. An account is created with its limits already set from the firm's own dollar
rules at a safety buffer (default 80%), so the bots stop before the firm's line. A live account
still needs Tito's go-ahead before any order is approved. The ledger refuses to add an account if
the firm's rules are older than 30 days, if the firm's account-count caps would be exceeded, or if
anything is missing. The firm is the final judge: the app only knows the rules typed in here.

Known approximation: the drawdown percent is taken against the account's high-water balance, which
grows with profit, while a firm's trailing drawdown is a fixed dollar distance. The safety buffer
absorbs this while profits are small. Revisit before a funded account is large.
"""
from datetime import datetime, timezone, timedelta

import ledger_chain as lc

STALE_DAYS = 30


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def set_firm_rules(conn, firm, *, rules_source, rules_checked_on, max_accounts=None,
                   max_funded_accounts=None, max_total_margin_cents=None, hedging_allowed=False,
                   now=None):
    """Record (or refresh) what Tito read on the firm's help center."""
    if not firm or not rules_source or not rules_checked_on:
        raise ValueError("firm, rules_source and rules_checked_on are required")
    datetime.strptime(rules_checked_on, "%Y-%m-%d")      # must be a real date
    conn.execute(
        "INSERT INTO prop_firm_caps (ts, firm, max_accounts, max_funded_accounts, max_total_margin_cents, "
        "hedging_allowed, rules_source, rules_checked_on) VALUES (?,?,?,?,?,?,?,?)",
        (now or _now(), firm, max_accounts, max_funded_accounts, max_total_margin_cents,
         1 if hedging_allowed else 0, rules_source, rules_checked_on))
    conn.commit()


def firm_rules(conn, firm):
    return conn.execute("SELECT max_accounts, max_funded_accounts, max_total_margin_cents, hedging_allowed, "
                        "rules_checked_on FROM prop_firm_caps_current WHERE firm = ?", (firm,)).fetchone()


def rules_are_stale(conn, firm, now=None):
    row = firm_rules(conn, firm)
    if row is None:
        return True
    today = datetime.strptime((now or _now())[:10], "%Y-%m-%d")
    return today - datetime.strptime(row[4], "%Y-%m-%d") > timedelta(days=STALE_DAYS)


def _counts(conn, firm):
    total = conn.execute("SELECT COUNT(*) FROM prop_accounts_current WHERE firm = ?", (firm,)).fetchone()[0]
    funded = conn.execute("SELECT COUNT(*) FROM prop_accounts_current WHERE firm = ? AND stage = 'funded'",
                          (firm,)).fetchone()[0]
    return total, funded


def add_prop_account(conn, *, name, firm, platform, rule_set_name, size_cents, instrument_caps,
                     stage="evaluation", market="futures", mode="live", buffer_pct=80.0,
                     risk_per_trade_pct=1.0, max_leverage=20.0, reason="added by Tito", now=None):
    """Create the account, its limits, instrument caps and the firm capital entry. Returns account id."""
    now = now or _now()
    if mode not in ("paper", "live", "prop_sim"):
        raise ValueError("bad mode")
    if stage not in ("evaluation", "funded"):
        raise ValueError("bad stage")
    if not instrument_caps or any(v <= 0 for v in instrument_caps.values()):
        raise ValueError("give a contract cap above zero for every instrument the account may trade")
    if not (0 < buffer_pct <= 100):
        raise ValueError("buffer_pct must be above 0 and at most 100")
    rs = conn.execute("SELECT id, max_drawdown_cents, daily_loss_cents FROM prop_rule_sets WHERE name = ?",
                      (rule_set_name,)).fetchone()
    if rs is None:
        raise ValueError("unknown rule set: copy the firm's rules into prop_rule_sets first")
    rule_id, dd_cents, daily_cents = rs
    caps = firm_rules(conn, firm)
    if caps is None:
        raise ValueError("record the firm's rules first (set_firm_rules)")
    if rules_are_stale(conn, firm, now):
        raise ValueError(f"the firm's rules were last checked more than {STALE_DAYS} days ago: "
                         "read them again and record them first")
    max_accounts, max_funded = caps[0], caps[1]
    total, funded = _counts(conn, firm)
    if max_accounts is not None and total >= max_accounts:
        raise ValueError(f"{firm} allows at most {max_accounts} accounts and {total} are already set up")
    if stage == "funded" and max_funded is not None and funded >= max_funded:
        raise ValueError(f"{firm} allows at most {max_funded} funded accounts and {funded} are already set up")
    if size_cents <= 0:
        raise ValueError("size must be above zero")
    dd_pct = buffer_pct / 100.0 * dd_cents / size_cents * 100.0
    daily_pct = (buffer_pct / 100.0 * daily_cents / size_cents * 100.0) if daily_cents else min(8.0, dd_pct)
    try:
        conn.execute("BEGIN")
        cur = conn.execute(
            "INSERT INTO accounts (name, market, mode, funding_source, platform, created_ts) "
            "VALUES (?,?,?,?,?,?)", (name, market, mode, "prop_firm", platform, now))
        acct = cur.lastrowid
        conn.execute(
            "INSERT INTO limits (account_id, effective_ts, budget_cap_cents, risk_per_trade_pct, daily_loss_pct, "
            "max_drawdown_pct, max_leverage, require_stop, set_by, reason) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (acct, now, size_cents, risk_per_trade_pct, daily_pct, dd_pct, max_leverage, 1, "user", reason))
        for instrument, cap in instrument_caps.items():
            conn.execute("INSERT INTO instrument_limits (account_id, instrument, effective_ts, max_contracts, reason) "
                         "VALUES (?,?,?,?,?)", (acct, instrument, now, cap, reason))
        conn.execute(
            "INSERT INTO prop_accounts (ts, account_id, firm, rule_set_id, size_cents, stage, buffer_pct, note) "
            "VALUES (?,?,?,?,?,?,?,?)", (now, acct, firm, rule_id, size_cents, stage, buffer_pct, reason))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    # The firm's capital is recorded as a deposit. It is never counted as earned.
    lc.append_entry(conn, ts=now, account_id=acct, entry_type="deposit", amount_cents=size_cents,
                    reasoning=f"{firm} account capital (not earned)")
    return acct


def set_stage(conn, account_id, stage, now=None):
    """Move an account from evaluation to funded (or back). Respects the firm's funded cap."""
    cur = conn.execute("SELECT firm, rule_set_id, size_cents, buffer_pct, stage FROM prop_accounts_current "
                       "WHERE account_id = ?", (account_id,)).fetchone()
    if cur is None:
        raise ValueError("not a prop account")
    firm, rule_id, size, buf, old = cur
    caps = firm_rules(conn, firm)
    if stage == "funded" and old != "funded" and caps and caps[1] is not None:
        if _counts(conn, firm)[1] >= caps[1]:
            raise ValueError(f"{firm} allows at most {caps[1]} funded accounts")
    conn.execute("INSERT INTO prop_accounts (ts, account_id, firm, rule_set_id, size_cents, stage, buffer_pct, note) "
                 "VALUES (?,?,?,?,?,?,?,?)", (now or _now(), account_id, firm, rule_id, size, stage, buf,
                                              f"stage changed from {old} to {stage}"))
    conn.commit()
