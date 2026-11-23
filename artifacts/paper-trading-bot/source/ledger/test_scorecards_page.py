import os
import tempfile
import unittest
from unittest import mock

import dashboard
import scorecards as sc
import setup_paper as sp


def fake(strategy, pnls):
    return dict(strategy=strategy, strategy_id=1, market="futures", **sc.stats(pnls, variants=3))


class ScorecardsPage(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        db = os.path.join(d, "l.db")
        conn = sp.init_db(db)
        sp.create_paper_account(conn, now="2026-10-01T00:00:00Z")
        conn.close()
        app = dashboard.create_app(db, os.path.join(d, "n"), os.path.join(d, "hb.json"), token="tok", secret="s")
        app.testing = True
        self.c = app.test_client()

    def login(self):
        self.c.post("/login", data={"token": "tok"})

    def test_needs_login(self):
        self.assertIn(self.c.get("/scorecards").status_code, (302, 401, 403))

    def test_empty_ledger_says_nothing_to_score(self):
        self.login()
        r = self.c.get("/scorecards")
        self.assertEqual(r.status_code, 200)
        self.assertIn("nothing to score", r.get_data(as_text=True))

    def test_shows_cards_with_verdicts(self):
        self.login()
        rows = [fake("few-trades", [100, -50, 80]), fake("many-trades", [300, -100] * 25 + [250] * 10)]
        with mock.patch.object(sc, "compute", return_value=rows):
            html = self.c.get("/scorecards").get_data(as_text=True)
        self.assertIn("few-trades", html)
        self.assertIn("3 of 30 needed", html)
        self.assertIn("Not proven", html)
        self.assertIn("many-trades", html)
        self.assertIn("60 of 30 needed", html)
        self.assertIn("Variants tested", html)

    def test_home_links_to_page(self):
        self.login()
        self.assertIn('href="/scorecards"', self.c.get("/").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
