"""Explicit development integration check; NOT part of offline unittest discovery.

Uses PostgreSQL's real types, constraints, views and SQL. Every test write remains
inside one outer transaction, rolled back even on failure. No real login secret is
used. Never runs against a published app or creates any schema objects.
"""
import json
import os
import uuid

import dashboard
import ledger_chain as lc
import postgres_storage as pg
import setup_paper
from unittest import mock


class RollbackHarness(pg.Connection):
    """Isolate logical app transactions in savepoints inside a rollback-only test."""
    def __init__(self, raw):
        super().__init__(raw)
        self.logical_transaction = False

    @property
    def in_transaction(self):
        return self.logical_transaction

    def begin(self, *, read_only=False):
        if self.logical_transaction:
            raise RuntimeError("already in transaction")
        self._raw.execute("SAVEPOINT batch7_write")
        self._raw.execute("SELECT pg_advisory_xact_lock(%s)", (pg.WRITE_LOCK,))
        self.logical_transaction = True

    def commit(self):
        if self.logical_transaction:
            self._raw.execute("RELEASE SAVEPOINT batch7_write")
            self.logical_transaction = False

    def rollback(self):
        if self.logical_transaction:
            self._raw.execute("ROLLBACK TO SAVEPOINT batch7_write")
            self._raw.execute("RELEASE SAVEPOINT batch7_write")
            self.logical_transaction = False

    def close(self):
        # Match a real connection's disposal of pending work without closing
        # the outer rollback-only transaction owned by this check.
        self.rollback()


def main():
    if os.environ.get("REPLIT_DEPLOYMENT") == "1":
        raise RuntimeError("Development integration check only")
    if not pg.enabled():
        raise RuntimeError("Run with LEDGER_BACKEND=postgres after confirming the development target")
    real = pg.connect()
    pg.check_schema(real)
    before_head = lc.chain_head(real)
    before_counts = {name: real.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
                     for name in pg.catalog()[1]}
    raw = real._raw
    raw.execute("BEGIN")
    conn = RollbackHarness(raw)
    checked = []
    try:
        account = setup_paper.create_paper_account(conn, name="rollback-check-" + uuid.uuid4().hex)
        now = lc.utc_now()
        # Two closed paper fills exercise joins, GROUP BY, prices and integer P&L.
        for side, price in (("buy", 21000.0), ("sell", 21001.0)):
            cur = conn.execute(
                "INSERT INTO orders (order_uid,ts,account_id,proposed_by,instrument,side,quantity,"
                "entry_price,decision,checks) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (uuid.uuid4().hex, now, account, "rollback-check", "MNQ", side, 1, price, "approved", "{}"))
            order_id = cur.lastrowid
            conn.execute("INSERT INTO fills (order_id,ts,quantity,price) VALUES (?,?,?,?)",
                         (order_id, now, 1, price))
            conn.commit()
        lc.append_entry(conn, account_id=account, entry_type="realized_pnl", amount_cents=200,
                        order_id=order_id, reasoning="rollback-only adapter check")
        assert lc.verify_chain(conn)[0]
        checked.append("paper account, orders, fills, chain and generated IDs")
        partial = conn.execute(
            "INSERT INTO orders (order_uid,ts,account_id,proposed_by,instrument,side,quantity,"
            "entry_price,margin_per_unit_cents,decision,checks) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (uuid.uuid4().hex, now, account, "rollback-check", "MNQ", "buy", 0.5, 21000, 5, "approved", "{}"))
        conn.execute("INSERT INTO fills (order_id,ts,quantity,price) VALUES (?,?,?,?)",
                     (partial.lastrowid, now, 0.5, 21000))
        conn.commit()
        assert conn.execute("SELECT committed_cents FROM committed_capital WHERE account_id=?",
                            (account,)).fetchone()[0] == 3
        checked.append("SQLite-compatible conservative rounding of margin cents")

        app = dashboard.create_app("ignored.db", "research_notes", "data/heartbeat.json",
                                   token="rollback-only-test", secret="rollback-only-session")
        app.testing = True
        client = app.test_client()
        with client.session_transaction() as session:
            session.update(ok=True, csrf="rollback-only")
        with mock.patch.object(pg, "connect", return_value=conn):
            for path in ("/", f"/account/{account}", "/decisions", "/scorecards",
                         "/to-add", "/share", "/improvements", "/api/status"):
                response = client.get(path)
                assert response.status_code == 200, (path, response.status_code)
                checked.append("GET " + path)
            import weekly_view
            assert any(trade["order_id"] == order_id
                       for day in weekly_view.weekly_trades(conn)["days"] for trade in day["trades"])
            checked.append("weekly closed-fill report")
            response = client.post("/control", data=dict(csrf="rollback-only", action="pause", scope="system"))
            assert response.status_code == 302
            assert conn.execute("SELECT kind FROM instructions ORDER BY id DESC LIMIT 1").fetchone()[0] == "pause"
            import to_add
            response = client.post("/to-add/new", data=dict(csrf="rollback-only", market="futures-lucid",
                                  title="Rollback-only storage check", detail="Never committed", tag="ops",
                                  platform="All"))
            assert response.status_code == 302
            item = next(i for i in to_add.list_items(conn) if i["title"] == "Rollback-only storage check")
            response = client.post(f"/to-add/{item['id']}/status", data=dict(csrf="rollback-only", status="done"))
            assert response.status_code == 302
            assert next(i for i in to_add.list_items(conn) if i["id"] == item["id"])["status"] == "done"
            checked.append("POST controls and checklist create/status")
            response = client.post("/spend/plan", data=dict(csrf="rollback-only", budget="10.00", stop="2027-01-01"))
            assert response.status_code == 302
            response = client.post("/spend/cost", data=dict(csrf="rollback-only", amount="1.00",
                                   category="other", what="rollback-only cost"))
            assert response.status_code == 302
            import spend
            assert spend.status(conn)["spent_cents"] >= 100
            with client.session_transaction() as session:
                assert session["msg"] == "Cost saved."
            checked.append("POST spending routes")
            response = client.post("/improve/new", data=dict(csrf="rollback-only", area="code", severity="info",
                                   title="Rollback-only storage check", what_happened="Never committed"))
            assert response.status_code == 302
            note_id = conn.execute("SELECT id FROM improvement_notes ORDER BY id DESC LIMIT 1").fetchone()[0]
            response = client.post(f"/improve/{note_id}/status", data=dict(csrf="rollback-only", status="done"))
            assert response.status_code == 302
            assert conn.execute("SELECT status FROM improvement_note_status ORDER BY id DESC LIMIT 1").fetchone()[0] == "done"
            checked.append("POST improvement create/status")
            import ops_tools
            digest = ops_tools.weekly_digest_from_path("ignored.db")
            assert "Weekly trading bots digest" in digest["text"]
            checked.append("weekly digest on PostgreSQL")
            import pred_report
            assert pred_report.report("ignored.db")
            checked.append("prediction report on PostgreSQL")
            import circuit_breaker
            result = circuit_breaker.evaluate(conn, dict(
                order_uid=uuid.uuid4().hex, account_id=account, proposed_by="rollback-check",
                instrument="MNQ", side="buy", quantity=1, entry_price=21000, stop_price=20999,
                leverage=1, margin_per_unit_cents=10000))
            assert result["decision"] in ("approved", "refused")
            assert all(check["name"] != "breaker_error" for check in result["checks"])
            checked.append("circuit breaker transaction and refusal checks")
        assert lc.verify_chain(conn)[0]
    finally:
        raw.rollback()
        real.close()
    after = pg.connect()
    try:
        assert lc.chain_head(after) == before_head
        for name, count in before_counts.items():
            assert after.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] == count, name
        print(json.dumps(dict(passed=checked, all_test_writes_rolled_back=True), sort_keys=True))
    finally:
        after.close()


if __name__ == "__main__":
    main()
