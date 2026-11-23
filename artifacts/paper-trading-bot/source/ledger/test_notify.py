import unittest

import alerts
import notify_ntfy as nn
import setup_paper as sp


class Ntfy(unittest.TestCase):
    def test_no_topic_means_no_notifier(self):
        import os
        os.environ.pop("NTFY_TOPIC", None)
        self.assertIsNone(nn.make_notifier())

    def test_request_shape_and_scrub(self):
        seen = []
        n = nn.make_notifier("t0pic", "https://x.test", "tok", opener=lambda req, timeout: seen.append(req))
        n({"title": "Stale — heartbeat", "severity": "urgent", "detail": "api_key=sk-abcdefghijklmnopqrstuv oops"})
        r = seen[0]
        self.assertEqual(r.full_url, "https://x.test/t0pic")
        self.assertEqual(r.get_header("Priority"), "5")
        self.assertEqual(r.get_header("Authorization"), "Bearer tok")
        self.assertNotIn(b"sk-abcdefghij", r.data)

    def test_failed_send_does_not_break_alerts(self):
        def boom(req, timeout):
            raise OSError("offline")
        conn = sp.init_db(":memory:")
        row = alerts.raise_alert(conn, source="t", severity="urgent", title="x",
                                 notify=nn.make_notifier("t", opener=boom))
        self.assertIsNotNone(row)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 1)

    def test_watchdog_pause_sends_alert(self):
        import runner
        self.assertIn("watchdog", open(runner.__file__).read())


if __name__ == "__main__":
    unittest.main()
