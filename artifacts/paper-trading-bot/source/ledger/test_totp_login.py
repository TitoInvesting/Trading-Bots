import os
import tempfile
import unittest

import dashboard
import setup_paper as sp
import totp

SECRET = "JBSWY3DPEHPK3PXP"
NOW = 1_700_000_000


class Totp(unittest.TestCase):
    def test_rfc6238_vector(self):
        # RFC 6238 SHA-1 test secret "12345678901234567890" at T=59 gives 94287082; last 6 digits 287082
        sec = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        self.assertEqual(totp.code_at(sec, 59 // 30), "287082")

    def test_verify_window_and_replay(self):
        step = NOW // 30
        good = totp.code_at(SECRET, step)
        self.assertEqual(totp.verify(SECRET, good, now=NOW), step)
        self.assertIsNone(totp.verify(SECRET, good, now=NOW, last_step=step))
        self.assertEqual(totp.verify(SECRET, totp.code_at(SECRET, step - 1), now=NOW), step - 1)
        self.assertIsNone(totp.verify(SECRET, totp.code_at(SECRET, step - 5), now=NOW))
        for bad in ("", "abc", "12345", "1234567", None):
            self.assertIsNone(totp.verify(SECRET, bad, now=NOW))

    def test_new_secret_and_uri(self):
        s = totp.new_secret()
        self.assertEqual(len(totp.code_at(s, 1)), 6)
        self.assertIn("secret=" + s, totp.uri(s))


class Login(unittest.TestCase):
    def make(self, secret=SECRET, live=False):
        d = tempfile.mkdtemp()
        db = os.path.join(d, "l.db")
        conn = sp.init_db(db)
        a = sp.create_paper_account(conn, now="2026-10-01T00:00:00Z")
        if live:
            conn.execute("UPDATE accounts SET mode = 'live' WHERE id = ?", (a,))
            conn.commit()
        conn.close()
        app = dashboard.create_app(db, os.path.join(d, "n"), os.path.join(d, "hb.json"), token="tok", secret="s", totp_secret=secret)
        app.testing = True
        return app.test_client()

    def now_code(self):
        import time
        return totp.code_at(SECRET, int(time.time() // 30))

    def test_token_alone_is_not_enough(self):
        c = self.make()
        self.assertEqual(c.post("/login", data={"token": "tok"}).status_code, 403)
        self.assertIn(c.get("/").status_code, (302, 401))

    def test_wrong_token_with_right_code_fails(self):
        c = self.make()
        self.assertEqual(c.post("/login", data={"token": "nope", "code": self.now_code()}).status_code, 403)

    def test_token_and_code_works_once(self):
        c = self.make()
        code = self.now_code()
        self.assertEqual(c.post("/login", data={"token": "tok", "code": code}).status_code, 302)
        self.assertEqual(c.get("/").status_code, 200)
        c = self.make()
        self.assertEqual(c.post("/login", data={"token": "tok", "code": code}).status_code, 302)
        self.assertEqual(c.post("/login", data={"token": "tok", "code": code}).status_code, 403)

    def test_login_page_asks_for_code_only_when_configured(self):
        self.assertIn("6-digit code", self.make().get("/login").get_data(as_text=True))
        self.assertNotIn("6-digit code", self.make(secret=None).get("/login").get_data(as_text=True))

    def test_no_secret_means_old_behaviour(self):
        os.environ.pop("DASH_TOTP_SECRET", None)
        self.assertEqual(self.make(secret=None).post("/login", data={"token": "tok"}).status_code, 302)

    def test_lockout_after_five_failures(self):
        c = self.make()
        for _ in range(5):
            self.assertEqual(c.post("/login", data={"token": "bad", "code": "000000"}).status_code, 403)
        r = c.post("/login", data={"token": "tok", "code": self.now_code()})
        self.assertEqual(r.status_code, 429)
        self.assertIn("Too many wrong tries", r.get_data(as_text=True))

    def test_warning_for_live_account_without_two_step(self):
        c = self.make(secret=None, live=True)
        c.post("/login", data={"token": "tok"})
        self.assertIn("NO TWO-STEP LOGIN", c.get("/").get_data(as_text=True))
        c = self.make(live=True)
        c.post("/login", data={"token": "tok", "code": self.now_code()})
        self.assertNotIn("NO TWO-STEP LOGIN", c.get("/").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
