import unittest

import llm_agent as la
import prompt_versions as pv
import setup_paper as sp
from test_llm_agent import ENTRY, Fake, Feed, Inner, T

N = "llm-review"
CASES = [(i, lambda out: "take" in out) for i in range(5)]
run_ok = lambda text, inp: "take or skip"
run_bad = lambda text, inp: "nothing"


class Versions(unittest.TestCase):
    def setUp(self):
        self.conn = sp.init_db(":memory:")
        sp.create_paper_account(self.conn, now=T)

    def test_new_version_starts_in_testing_and_numbers_up(self):
        self.assertEqual(pv.register(self.conn, N, "a"), 1)
        self.assertEqual(pv.register(self.conn, N, "b"), 2)
        self.assertEqual(pv.versions(self.conn, N)[2]["status"], "testing")
        self.assertIsNone(pv.production(self.conn, N))

    def test_cannot_promote_untested_or_failing_or_too_few(self):
        v = pv.register(self.conn, N, "a")
        with self.assertRaises(ValueError):
            pv.promote(self.conn, N, v)
        pv.run_evals(self.conn, N, v, CASES, run_bad)
        with self.assertRaises(ValueError):
            pv.promote(self.conn, N, v)
        pv.run_evals(self.conn, N, v, CASES[:2], run_ok)
        with self.assertRaises(ValueError):
            pv.promote(self.conn, N, v)

    def test_run_that_raises_counts_as_failed(self):
        v = pv.register(self.conn, N, "a")
        def boom(t, i):
            raise RuntimeError("x")
        self.assertEqual(pv.run_evals(self.conn, N, v, CASES, boom), (0, 5))

    def test_promote_retires_the_old_one_and_can_switch_back(self):
        v1, v2 = pv.register(self.conn, N, "one"), pv.register(self.conn, N, "two")
        for v in (v1, v2):
            pv.run_evals(self.conn, N, v, CASES, run_ok)
        pv.promote(self.conn, N, v1)
        pv.promote(self.conn, N, v2)
        self.assertEqual(pv.production(self.conn, N), (2, "two"))
        self.assertEqual(pv.versions(self.conn, N)[1]["status"], "retired")
        pv.promote(self.conn, N, v1)
        self.assertEqual(pv.production(self.conn, N), (1, "one"))

    def test_editing_text_means_a_new_version_that_needs_new_tests(self):
        v1 = pv.register(self.conn, N, "one")
        pv.run_evals(self.conn, N, v1, CASES, run_ok)
        pv.promote(self.conn, N, v1)
        v2 = pv.register(self.conn, N, "one, edited")
        with self.assertRaises(ValueError):
            pv.promote(self.conn, N, v2)
        self.assertEqual(pv.production(self.conn, N)[0], 1)


class Wiring(unittest.TestCase):
    def setUp(self):
        self.conn = sp.init_db(":memory:")
        sp.create_paper_account(self.conn, now=T)

    def _prompt_sent(self):
        seen = []
        class Spy(Fake):
            def complete(s, prompt, mt):
                seen.append(prompt)
                return super().complete(prompt, mt)
        la.LLMReviewBot(Inner(ENTRY), Spy('{"action":"take","size_factor":1,"reason":"ok"}')).propose(self.conn, 1, Feed())
        return seen[0]

    def test_built_in_text_until_a_version_is_promoted(self):
        self.assertIn("You review ONE proposed futures entry", self._prompt_sent())
        v = pv.register(self.conn, N, "CUSTOM HEADER")
        self.assertIn("You review ONE", self._prompt_sent())          # testing versions are never used
        pv.run_evals(self.conn, N, v, CASES, run_ok)
        pv.promote(self.conn, N, v)
        sent = self._prompt_sent()
        self.assertIn("CUSTOM HEADER", sent)
        self.assertNotIn("You review ONE", sent)
        self.assertIn("<proposal>", sent)                              # the data sections are always added by code

    def test_model_call_note_records_which_version(self):
        self._prompt_sent()
        d = self.conn.execute("SELECT detail FROM log_events WHERE reasoning = 'model call'").fetchone()[0]
        self.assertIn('"prompt_version": "built-in"', d)


if __name__ == "__main__":
    unittest.main()
