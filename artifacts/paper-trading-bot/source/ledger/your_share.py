"""Your share: what prop-firm accounts have actually paid you, what they cost, and an assumed profit split.

Recorded money only comes from the ledger: 'payout' entries (paid to you) and 'eval_fee' entries (paid by you).
The estimate is trading results (after fees) times a split percentage you type in. The split is an assumption, not a
verified Lucid number, and practice accounts' profit is never real money."""
import money_made


def summary(conn, split_pct=90.0):
    rows = []
    for aid, name, mode in conn.execute("SELECT id, name, mode FROM accounts WHERE mode IN ('prop_sim','live') ORDER BY id"):
        paid = conn.execute("SELECT COALESCE(-SUM(amount_cents),0) FROM entries WHERE account_id = ? AND entry_type = 'payout'", (aid,)).fetchone()[0]
        fees = conn.execute("SELECT COALESCE(-SUM(amount_cents),0) FROM entries WHERE account_id = ? AND entry_type = 'eval_fee'", (aid,)).fetchone()[0]
        made = money_made.summary(conn, [aid])["totals"]["all"]
        est = int(max(0, made) * split_pct / 100)
        rows.append(dict(id=aid, name=name, mode=mode, paid=paid, fees=fees, net=paid - fees, trading=made, estimate=est))
    tot = {k: sum(r[k] for r in rows) for k in ("paid", "fees", "net", "trading", "estimate")}
    return dict(rows=rows, total=tot, split_pct=split_pct)
