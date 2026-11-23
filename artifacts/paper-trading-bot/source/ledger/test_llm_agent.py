import unittest

import llm_agent as la
import setup_paper as sp

T = "2026-11-17T10:00:00Z"
ENTRY = dict(order_uid="u1", account_id=1, proposed_by="trend-mnq", instrument="MNQ", side="buy", quantity=4,
             entry_price=100.0, stop_price=90.0, leverage=None, margin_per_unit_cents=50000, risk_cents=4000,
             reasoning="entry")
EXIT = dict(ENTRY, order_uid="u2", side="sell", stop_price=None, risk_cents=0, margin_per_unit_cents=0)


class Feed:
    def history(self, inst):
        return [dict(ts=T, o=1, h=2, l=0, c=1)] * 5


class Inner:
    name, instrument = "trend-mnq", "MNQ"

    def __init__(self, p):
        self.p = p

    def propose(self, *a):
        return self.p


class Fake:
    def __init__(self, text="", exc=None, tin=500, tout=50):
        self.text, self.exc, self.tin, self.tout, self.calls = text, exc, tin, tout, 0

    def complete(self, prompt, max_tokens):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self.text, self.tin, self.tout


class Review(unittest.TestCase):
    def setUp(self):
        self.conn = sp.init_db(":memory:")
        sp.create_paper_account(self.conn, now=T)

    def run_bot(self, p, client, **caps):
        return la.LLMReviewBot(Inner(p), client, **caps).propose(self.conn, 1, Feed())

    def test_take_passes_through(self):
        out = self.run_bot(ENTRY, Fake('{"action":"take","size_factor":1,"reason":"ok"}'))
        self.assertEqual(out["quantity"], 4)
        self.assertEqual(out["stop_price"], 90.0)

    def test_shrink_never_enlarges(self):
        out = self.run_bot(ENTRY, Fake('{"action":"take","size_factor":5,"reason":"x"}'))
        self.assertEqual(out["quantity"], 4)
        out = self.run_bot(ENTRY, Fake('{"action":"take","size_factor":0.5,"reason":"x"}'))
        self.assertEqual((out["quantity"], out["risk_cents"]), (2, 2000))

    def test_skip_and_garbage_and_errors_skip_the_entry(self):
        for c in (Fake('{"action":"skip","reason":"no"}'), Fake("blah"), Fake(exc=RuntimeError("net")),
                  Fake('{"action":"take","size_factor":0}'), None):
            self.assertIsNone(self.run_bot(ENTRY, c))

    def test_exit_never_reviewed(self):
        f = Fake("blah")
        self.assertEqual(self.run_bot(EXIT, f)["side"], "sell")
        self.assertEqual(f.calls, 0)

    def test_daily_cap_stops_calls_and_spend_is_recorded(self):
        f = Fake('{"action":"take","size_factor":1}', tin=1000, tout=100)
        caps = dict(per_day_cents=0.2)
        taken = [self.run_bot(ENTRY, f, **caps) for _ in range(10)]
        self.assertLess(f.calls, 10)
        self.assertTrue(any(t is None for t in taken))
        self.assertGreater(la.spent_today_cents(self.conn), 0)

    def test_per_decision_cap(self):
        f = Fake('{"action":"take"}')
        self.assertIsNone(self.run_bot(ENTRY, f, per_decision_cents=0.0001))
        self.assertEqual(f.calls, 0)

    def test_parse_rejects_nan_and_bad_action(self):
        self.assertIsNone(la.parse_review('{"action":"take","size_factor":NaN}'))
        self.assertIsNone(la.parse_review('{"action":"buy more"}'))


if __name__ == "__main__":
    unittest.main()
