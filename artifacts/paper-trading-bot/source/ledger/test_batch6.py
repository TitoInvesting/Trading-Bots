"""Batch 6 uses temporary ledgers and Flask clients; no external services or real credentials."""
import contextlib
import json
import os
import re
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html import unescape
from html.parser import HTMLParser
from unittest.mock import patch

import dashboard
import improvement_notes as imp
import ledger_chain as lc
import predictions
import setup_paper as sp
import to_add

NOW = "2026-12-01T17:00:00Z"
NOTES = os.path.join(os.path.dirname(__file__), "research_notes")


def rule_fields(**changes):
    fields = dict(platform="kalshi", market_type="weather_high", settlement_source="Owner-verified station report",
                  cutoff_rule="Owner-verified midnight cutoff", tie_rule="Owner-verified ties",
                  fee_formula="Owner-verified fees", eligibility_note="Owner-verified shadow eligibility",
                  rules_checked_on=datetime.now(timezone.utc).date().isoformat())
    fields.update(changes)
    return fields


class ChecklistTests(unittest.TestCase):
    def setUp(self):
        self.conn = sp.init_db(":memory:")
        self.addCleanup(self.conn.close)

    def test_seed_is_idempotent_and_covers_ordered_markets(self):
        count = to_add.seed_defaults(self.conn, now=NOW)
        rows = to_add.list_items(self.conn)
        self.assertEqual(len(rows), count)
        self.assertEqual(count, 22)
        self.assertEqual(list(dict.fromkeys(r["market"] for r in rows)), [m[0] for m in to_add.MARKETS])
        self.assertEqual(to_add.seed_defaults(self.conn, now=NOW), 0)
        self.assertEqual(rows, to_add.list_items(self.conn))
        self.assertTrue(all(r["status"] == "todo" for r in rows))

    def test_seeds_real_remaining_owner_details_without_configuring_them(self):
        to_add.seed_defaults(self.conn)
        text = json.dumps(to_add.list_items(self.conn), ensure_ascii=False)
        for expected in ("Lucid 6", "2027 CME", "60+ day", "CLI vs METAR", "8:00 vs 8:29",
                         "CF Benchmarks BRTI", "California", "AAPL", "XSP", "Section 1256",
                         "DASH_TOTP_SECRET", "NTFY_TOPIC", "GEMINI_FREE_API_KEY", "$9 billing alert"):
            self.assertIn(expected, text)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 0)
        self.assertIsNone(predictions.get_venue_rules(self.conn, "kalshi", "weather_high"))

    def test_existing_custom_item_suppresses_defaults(self):
        to_add.add_item(self.conn, market="system", title="Custom owner item")
        self.assertEqual(to_add.seed_defaults(self.conn), 0)
        self.assertEqual(len(to_add.list_items(self.conn)), 1)

    def test_ids_monotonic_status_replay_and_no_row_updates(self):
        a = to_add.add_item(self.conn, market="weather", title="One", tag="rules")
        b = to_add.add_item(self.conn, market="system", title="Two")
        original = self.conn.execute("SELECT id, detail FROM log_events ORDER BY id").fetchall()
        for status in ("done", "blocked", "todo"):
            to_add.set_status(self.conn, a, status)
            self.assertEqual(to_add.list_items(self.conn, market="weather")[0]["status"], status)
        c = to_add.add_item(self.conn, market="weather", title="Three")
        self.assertEqual((a, b, c), (1, 2, 3))
        self.assertEqual(original, self.conn.execute("SELECT id, detail FROM log_events ORDER BY id LIMIT 2").fetchall())
        self.assertEqual(self.conn.execute("SELECT DISTINCT kind FROM log_events WHERE actor='to_add'").fetchall(),
                         [("config_change",)])

    def test_filters_and_validation(self):
        a = to_add.add_item(self.conn, market="weather", title="Rule", tag="rules")
        to_add.add_item(self.conn, market="macro", title="Verify", tag="verify")
        to_add.set_status(self.conn, a, "blocked")
        self.assertEqual(len(to_add.list_items(self.conn, market="weather", tag="rules", status="blocked")), 1)
        self.assertEqual(to_add.list_items(self.conn, status="done"), [])
        for kwargs in (dict(market="invalid"), dict(tag="invalid"), dict(status="invalid")):
            with self.assertRaises(ValueError):
                to_add.list_items(self.conn, **kwargs)
        for kwargs in (dict(market="invalid"), dict(title=" "), dict(detail=None), dict(tag="invalid"), dict(platform="")):
            fields = dict(market="system", title="Valid item")
            fields.update(kwargs)
            with self.assertRaises(ValueError):
                to_add.add_item(self.conn, **fields)
        for item_id, status in ((a, "invalid"), (999, "done"), (True, "done")):
            with self.assertRaises(ValueError):
                to_add.set_status(self.conn, item_id, status)

    def test_export_includes_role_rules_statuses_and_scrubs_all_text(self):
        item = to_add.add_item(self.conn, market="weather", title="token=not-a-real-token", tag="rules",
                               platform="Kalshi / Polymarket", detail="Owner secret=not-a-real-secret")
        predictions.set_venue_rules(self.conn, **rule_fields())
        text = to_add.export_for_ai(self.conn, item)
        for expected in ("TO-ADD ITEM FOR AI", "Meteorology Student", "Kalshi / Polymarket",
                         "kalshi / weather_high: ok", "polymarket / weather_high: missing",
                         "Hard limits stay in code", "Never guess", "paper"):
            self.assertIn(expected, text)
        self.assertNotIn("not-a-real-token", text)
        self.assertNotIn("not-a-real-secret", text)
        self.assertEqual(to_add.list_items(self.conn)[0]["status"], "todo")
        with self.assertRaises(ValueError):
            to_add.export_for_ai(self.conn, 999)

    def test_venue_statuses_are_latest_append_only_records(self):
        predictions.set_venue_rules(self.conn, **rule_fields(rules_checked_on="2026-09-01"))
        predictions.set_venue_rules(self.conn, **rule_fields(rules_checked_on="2026-12-01"))
        rows = to_add.venue_rule_statuses(self.conn, now=NOW)
        self.assertEqual(rows, [dict(platform="kalshi", market_type="weather_high",
                                    rules_checked_on="2026-12-01", status="ok")])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM log_events WHERE actor='venue_rules'").fetchone()[0], 2)

    def test_seed_and_status_leave_schema_and_hard_limits_unchanged(self):
        sp.create_paper_account(self.conn, now=NOW)
        schema = self.conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall()
        limits = self.conn.execute("SELECT * FROM limits").fetchall()
        to_add.seed_defaults(self.conn)
        to_add.set_status(self.conn, 1, "done")
        self.assertEqual(schema, self.conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall())
        self.assertEqual(limits, self.conn.execute("SELECT * FROM limits").fetchall())

    def test_concurrent_seeds_and_allocations_never_duplicate_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "checklist.db")
            sp.init_db(path).close()
            barrier = threading.Barrier(2)
            def seed_then_add(_):
                with contextlib.closing(lc.open_db(path)) as conn:
                    barrier.wait()
                    to_add.seed_defaults(conn)
                    return to_add.add_item(conn, market="system", title="Parallel owner item")
            with ThreadPoolExecutor(max_workers=2) as executor:
                ids = list(executor.map(seed_then_add, range(2)))
            self.assertEqual(sorted(ids), [23, 24])
            with contextlib.closing(lc.open_db(path)) as conn:
                self.assertEqual(len(to_add.list_items(conn)), 24)


class Forms(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.forms, self.current = [], None
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.current = dict(attrs, fields={})
        elif self.current is not None and tag in ("input", "textarea", "select", "button") and "name" in attrs:
            self.current["fields"][attrs["name"]] = attrs

    def handle_endtag(self, tag):
        if tag == "form" and self.current is not None:
            self.forms.append(self.current)
            self.current = None


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.db = os.path.join(self.directory.name, "test.db")
        self.conn = sp.init_db(self.db)
        self.addCleanup(self.conn.close)
        self.account = sp.create_paper_account(self.conn, now=NOW)
        self.app = dashboard.create_app(self.db, NOTES, os.path.join(self.directory.name, "heartbeat.json"),
                                        token="offline-test-token", secret="offline-test-cookie-secret", totp_secret=None)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def login(self):
        self.assertEqual(self.client.post("/login", data={"token": "offline-test-token"}).status_code, 302)
        with self.client.session_transaction() as session:
            return session["csrf"]

    def test_get_and_all_posts_require_login(self):
        self.assertEqual(self.client.get("/to-add").status_code, 302)
        for url in ("/to-add/new", "/to-add/1/status", "/to-add/1/export", "/to-add/rules"):
            self.assertEqual(self.client.post(url, data={"csrf": "fake"}).status_code, 302)
        self.assertEqual(to_add.list_items(self.conn), [])

    def test_renders_all_nine_markets_roles_and_seeds_once(self):
        self.login()
        html = self.client.get("/to-add").data.decode()
        for _, label, role in to_add.MARKETS:
            self.assertIn(label, unescape(html))
            self.assertIn(role, unescape(html))
        self.assertIn("22 open", html)
        self.client.get("/to-add")
        self.assertEqual(len(to_add.list_items(self.conn)), 22)
        self.assertIn("Owner-Entered Venue Rule Sheets", html)

    def test_filter_market_tag_status_and_bad_values(self):
        csrf = self.login()
        self.client.get("/to-add")
        self.client.post("/to-add/1/status", data={"csrf": csrf, "status": "blocked"})
        html = self.client.get("/to-add?market=futures-lucid&tag=rules&status=blocked").data.decode()
        articles = re.findall(r"<article.*?</article>", html, re.S)
        self.assertEqual(len(articles), 1)
        self.assertIn("Send Lucid 6", articles[0])
        self.assertEqual(len(re.findall(r"<article", self.client.get("/to-add?status=all").data.decode())), 22)
        for query in ("market=invalid", "tag=invalid", "status=invalid", "status="):
            self.assertEqual(self.client.get("/to-add?" + query).status_code, 400)
        self.assertEqual(self.client.get("/to-add?market=all&tag=all&status=all").status_code, 200)

    def test_all_mutations_reject_missing_or_bad_csrf_without_writes(self):
        self.login()
        before = self.conn.total_changes
        for url in ("/to-add/new", "/to-add/1/status", "/to-add/1/export", "/to-add/rules"):
            for fields in ({}, {"csrf": "bad"}):
                self.assertEqual(self.client.post(url, data=fields).status_code, 400)
        self.assertEqual(before, self.conn.total_changes)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM log_events WHERE actor IN ('to_add','venue_rules')").fetchone()[0], 0)

    def test_new_item_status_transitions_and_reopen_persist_after_reload(self):
        csrf = self.login()
        self.client.get("/to-add")
        self.assertEqual(self.client.post("/to-add/new", data=dict(csrf=csrf, market="weather", title="Owner custom item",
                                                                  detail="Confirm station", tag="verify", platform="Kalshi")).status_code, 302)
        item = to_add.list_items(self.conn)[-1]
        for status in ("done", "blocked", "todo"):
            result = self.client.post(f"/to-add/{item['id']}/status", data=dict(csrf=csrf, status=status))
            self.assertEqual(result.status_code, 302)
            self.assertEqual(to_add.list_items(self.conn)[-1]["status"], status)
        self.assertIn(b"Owner custom item", self.client.get("/to-add").data)
        self.assertEqual(self.client.post(f"/to-add/{item['id']}/status",
                                         data=dict(csrf=csrf, status="sent_to_claude")).status_code, 400)

    def test_export_scrubs_secrets_escapes_html_and_returns_to_checklist(self):
        csrf = self.login()
        item = to_add.add_item(self.conn, market="weather", title="<script>unsafe()</script>",
                               detail="token=not-a-real-token password=not-a-real-password", tag="rules")
        result = self.client.post(f"/to-add/{item}/export", data={"csrf": csrf})
        self.assertEqual(result.status_code, 200)
        for expected in (b"TO-ADD ITEM FOR AI", b"Meteorology Student", b'href="/to-add"', b"&lt;script&gt;"):
            self.assertIn(expected, result.data)
        for forbidden in (b"not-a-real-token", b"not-a-real-password", b"<script>unsafe()"):
            self.assertNotIn(forbidden, result.data)
        self.assertIn(b"Copying does not change checklist status", result.data)
        self.assertEqual(to_add.list_items(self.conn)[0]["status"], "todo")

    def test_exports_only_use_allowlisted_back_links(self):
        csrf = self.login()
        item = to_add.add_item(self.conn, market="system", title="Owner checklist")
        for back, expected in (("/improvements", "/improvements"), ("/", "/"),
                               ("https://example.com", "/"), ("//example.com", "/")):
            html = self.client.post(f"/to-add/{item}/export", data=dict(csrf=csrf, next=back)).data
            self.assertIn(f'href="{expected}"'.encode(), html)
        self.assertEqual(self.client.post("/to-add/9999/export", data=dict(csrf=csrf)).status_code, 404)

    def test_rules_form_saves_latest_and_displays_ok_stale_badges(self):
        csrf = self.login()
        result = self.client.post("/to-add/rules", data=dict(csrf=csrf, **rule_fields()))
        self.assertEqual(result.status_code, 302)
        html = self.client.get("/to-add").data
        self.assertIn(b'b-ok">OK', html)
        stale = (datetime.now(timezone.utc).date() - timedelta(days=31)).isoformat()
        self.client.post("/to-add/rules", data=dict(csrf=csrf, **rule_fields(rules_checked_on=stale)))
        self.assertIn(b"STALE &gt;30d", self.client.get("/to-add").data)
        self.assertEqual(predictions.get_venue_rules(self.conn, "kalshi", "weather_high")["rules_checked_on"], stale)

    def test_future_check_dates_fail_closed_and_do_not_show_ok(self):
        csrf = self.login()
        future = (datetime.now(timezone.utc).date() + timedelta(days=1)).isoformat()
        self.client.post("/to-add/rules", data=dict(csrf=csrf, **rule_fields(rules_checked_on=future)))
        self.assertIn(b"STALE &gt;30d", self.client.get("/to-add").data)
        self.assertEqual(predictions.rules_status(self.conn, "kalshi", "weather_high"), "stale")

    def test_rules_reject_missing_fields_and_invalid_date(self):
        csrf = self.login()
        for changes in (dict(settlement_source=""), dict(rules_checked_on="12/1/2026"), dict(rules_checked_on="2026-02-30")):
            fields = rule_fields(**changes)
            self.assertEqual(self.client.post("/to-add/rules", data=dict(csrf=csrf, **fields)).status_code, 400)
        self.assertIsNone(predictions.get_venue_rules(self.conn, "kalshi", "weather_high"))

    def test_ui_autoescapes_and_scrubs_user_text_on_write(self):
        csrf = self.login()
        self.client.post("/to-add/new", data=dict(csrf=csrf, market="system", title="<img src=x onerror=alert(1)>",
                                                 detail="api_key=not-a-real-key", platform="<b>App</b>"))
        html = self.client.get("/to-add").data
        self.assertIn(b"&lt;img", html)
        self.assertIn(b"&lt;b&gt;App", html)
        self.assertNotIn(b"<img src=x", html)
        self.assertNotIn(b"not-a-real-key", html)

    def test_navigation_all_pages_and_ai_label_rename(self):
        self.login()
        imp.add_note(self.conn, source="test", area="risk", severity="attention", title="Owner review",
                     what_happened="Offline fixture")
        for path in ("/", f"/account/{self.account}", "/decisions", "/scorecards", "/improvements", "/share", "/to-add"):
            page = self.client.get(path)
            self.assertEqual(page.status_code, 200, path)
            self.assertIn(b'href="/to-add"', page.data, path)
        for path in ("/", "/improvements", "/to-add"):
            page = self.client.get(path).data
            self.assertIn(b"Copy for AI", page, path)
            self.assertNotIn(b"Copy for Claude", page, path)
        self.assertIn(b"Sent to AI", self.client.get("/improvements").data)

    def test_improvement_export_renamed_but_internal_status_preserved(self):
        csrf = self.login()
        item = imp.add_note(self.conn, source="test", area="risk", severity="info", title="Owner review",
                             what_happened="Offline fixture")
        page = self.client.post(f"/improve/{item}/export", data=dict(csrf=csrf, next="/improvements")).data
        self.assertIn(b"IMPROVEMENT NOTE FOR AI", page)
        self.assertIn(b"Paste this into an AI chat", page)
        self.assertIn(b'href="/improvements"', page)
        self.assertEqual(imp.list_notes(self.conn, "sent_to_claude")[0]["id"], item)
        self.assertEqual(self.conn.execute("SELECT comment FROM improvement_note_status ORDER BY id DESC LIMIT 1").fetchone()[0],
                         "copied for AI")

    def test_rendered_forms_match_routes_and_csrf_contract(self):
        csrf = self.login()
        html = self.client.get("/to-add").data.decode()
        forms = Forms(html).forms
        posts = [f for f in forms if f.get("method") == "post"]
        self.assertTrue(posts)
        for form in posts:
            self.assertEqual(form["fields"]["csrf"]["value"], csrf)
        rules_form = next(f for f in posts if f["action"] == "/to-add/rules")
        self.assertEqual(set(rules_form["fields"]), {"csrf", *rule_fields()})
        for field in rule_fields():
            self.assertIn("required", rules_form["fields"][field])
        new_form = next(f for f in posts if f["action"] == "/to-add/new")
        self.assertEqual(set(new_form["fields"]), {"csrf", "market", "title", "detail", "tag", "platform"})
        self.assertIn("@media(min-width:700px)", html)
        self.assertIn("min-height:44px", html)

    def test_connections_close_on_new_route_success_and_error_paths(self):
        csrf = self.login()
        # Route + navigation context connections must be closed even if validation aborts.
        opened = []
        original = lc.open_db
        def track(*args, **kwargs):
            conn = original(*args, **kwargs)
            opened.append(conn)
            return conn
        with patch.object(dashboard.lc, "open_db", side_effect=track):
            self.client.get("/to-add")
            self.client.post("/to-add/new", data=dict(csrf=csrf, market="nope", title="Bad"))
            self.client.post("/to-add/999/status", data=dict(csrf=csrf, status="done"))
            self.client.post("/to-add/999/export", data=dict(csrf=csrf))
            self.client.post("/to-add/rules", data=dict(csrf=csrf))
        import sqlite3
        self.assertTrue(opened)
        for conn in opened:
            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")


if __name__ == "__main__":
    unittest.main()
