import os
import re
import tempfile
import unittest

import dashboard
import improvement_notes as imp
import setup_paper as sp


class ImprovementsPage(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.db = os.path.join(d, "l.db")
        self.conn = sp.init_db(self.db)
        self.addCleanup(self.conn.close)
        sp.create_paper_account(self.conn, now="2026-10-01T00:00:00Z")
        self.n1 = imp.add_note(self.conn, source="user", area="risk", severity="urgent", title="Stops too wide", what_happened="x")
        self.n2 = imp.add_note(self.conn, source="system", area="code", severity="info", title="<b>tidy</b> logs", what_happened="y")
        app = dashboard.create_app(self.db, os.path.join(d, "n"), os.path.join(d, "hb.json"), token="tok", secret="s")
        app.testing = True
        self.c = app.test_client()

    def login(self):
        self.c.post("/login", data={"token": "tok"})

    def csrf(self, path="/improvements"):
        return re.search(r'name="csrf" value="([0-9a-f]+)"', self.c.get(path).get_data(as_text=True)).group(1)

    def test_needs_login(self):
        self.assertIn(self.c.get("/improvements").status_code, (302, 401, 403))

    def test_lists_open_notes_urgent_first_and_escapes(self):
        self.login()
        html = self.c.get("/improvements").get_data(as_text=True)
        self.assertLess(html.index("Stops too wide"), html.index("tidy"))
        self.assertNotIn("<b>tidy</b>", html)

    def test_area_and_status_filters_and_bad_values(self):
        self.login()
        html = self.c.get("/improvements?area=risk").get_data(as_text=True)
        self.assertIn("Stops too wide", html)
        self.assertNotIn("tidy", html)
        self.assertEqual(self.c.get("/improvements?status=bogus").status_code, 400)
        self.assertEqual(self.c.get("/improvements?area=bogus").status_code, 400)
        self.assertIn("No notes match", self.c.get("/improvements?status=done").get_data(as_text=True))

    def test_done_returns_to_this_page_and_moves_note(self):
        self.login()
        r = self.c.post(f"/improve/{self.n1}/status", data={"csrf": self.csrf(), "status": "done", "next": "/improvements"})
        self.assertEqual(r.headers["Location"].split("?")[0].rstrip("/").split("/")[-1], "improvements")
        self.assertNotIn("Stops too wide", self.c.get("/improvements").get_data(as_text=True))
        self.assertIn("Stops too wide", self.c.get("/improvements?status=done").get_data(as_text=True))

    def test_next_cannot_point_elsewhere(self):
        self.login()
        r = self.c.post(f"/improve/{self.n1}/status", data={"csrf": self.csrf(), "status": "done", "next": "https://evil.example/"})
        self.assertNotIn("evil", r.headers["Location"])

    def test_new_note_from_page(self):
        self.login()
        r = self.c.post("/improve/new", data={"csrf": self.csrf(), "area": "data", "severity": "attention", "title": "Bad bar",
                                              "what_happened": "gap", "next": "/improvements"})
        self.assertTrue(r.headers["Location"].endswith("/improvements"))
        self.assertIn("Bad bar", self.c.get("/improvements").get_data(as_text=True))

    def test_home_links_to_page(self):
        self.login()
        self.assertIn('href="/improvements"', self.c.get("/").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
