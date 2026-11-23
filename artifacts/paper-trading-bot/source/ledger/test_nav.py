import os
import tempfile
import unittest

import dashboard
import setup_paper as sp


class Nav(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        db = os.path.join(d, "l.db")
        conn = sp.init_db(db)
        self.a = sp.create_paper_account(conn, now="2026-10-01T00:00:00Z")
        self.b = sp.create_paper_account(conn, name="<i>second</i>", now="2026-10-01T00:00:00Z")
        conn.close()
        app = dashboard.create_app(db, os.path.join(d, "n"), os.path.join(d, "hb.json"), token="tok", secret="s")
        app.testing = True
        self.c = app.test_client()

    def login(self):
        self.c.post("/login", data={"token": "tok"})

    def test_every_page_has_menu_and_switcher(self):
        self.login()
        for path in ("/", "/decisions", "/scorecards", "/improvements", f"/account/{self.a}"):
            html = self.c.get(path).get_data(as_text=True)
            for label in ("Home", "Decisions", "Scorecards", "Improvements", "Open account"):
                self.assertIn(label, html, path)

    def test_current_page_marked_and_names_escaped(self):
        self.login()
        html = self.c.get("/decisions").get_data(as_text=True)
        self.assertIn('<a href="/decisions" class="here">', html)
        self.assertNotIn("<i>second</i>", html)

    def test_switch_goes_to_account_and_rejects_unknown(self):
        self.login()
        r = self.c.get(f"/switch?account={self.b}")
        self.assertTrue(r.headers["Location"].endswith(f"/account/{self.b}"))
        self.assertEqual(self.c.get("/switch?account=999").status_code, 404)
        self.assertEqual(self.c.get("/switch").status_code, 404)

    def test_switch_needs_login_and_login_page_has_no_menu(self):
        self.assertIn(self.c.get("/switch?account=1").status_code, (302, 401, 403))
        self.assertNotIn("Open account", self.c.get("/login").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
