import unittest

import lucid_rules as lr
import official_calendar as oc
import setup_paper as sp

ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART;TZID=America/New_York:20261210T083000
SUMMARY:Consumer Price Index for
  November 2026
END:VEVENT
BEGIN:VEVENT
DTSTART:20261204T133000Z
SUMMARY:Employment Situation for November 2026
END:VEVENT
BEGIN:VEVENT
DTSTART:20261211T083000
SUMMARY:Producer Price Index for November 2026
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261212
SUMMARY:Consumer Price Index all day
END:VEVENT
BEGIN:VEVENT
DTSTART:20261209T083000
SUMMARY:Import and Export Prices
END:VEVENT
END:VCALENDAR
"""
NOW = "2026-12-01T12:00:00Z"


class Official(unittest.TestCase):
    def setUp(self):
        self.conn = sp.init_db(":memory:")

    def test_parse_zones_folding_and_filter(self):
        ev = {e["name"]: e["ts_utc"] for e in oc.parse_ics(ICS)}
        self.assertEqual(ev["Consumer Price Index for November 2026"], "2026-12-10T13:30:00Z")   # winter: ET = UTC-5
        self.assertEqual(ev["Employment Situation for November 2026"], "2026-12-04T13:30:00Z")
        self.assertEqual(ev["Producer Price Index for November 2026"], "2026-12-11T13:30:00Z")   # zone-less read as ET
        self.assertEqual(len(ev), 3)                                                              # all-day and unrelated skipped

    def test_fomc_decision_at_2pm_eastern(self):
        self.assertEqual(oc.fomc_events(["2026-12-09"])[0]["ts_utc"], "2026-12-09T19:00:00Z")
        self.assertEqual(oc.fomc_events(["2026-07-29"])[0]["ts_utc"], "2026-07-29T18:00:00Z")      # summer time

    def test_garbage_is_skipped_not_guessed(self):
        self.assertEqual(oc.parse_ics("BEGIN:VEVENT\nDTSTART:soon\nSUMMARY:Consumer Price Index\nEND:VEVENT"), [])

    def test_load_is_idempotent_and_not_coverage(self):
        self.assertEqual(oc.load_official(self.conn, ICS, ["2026-12-09"], now=NOW), 4)
        self.assertEqual(oc.load_official(self.conn, ICS, ["2026-12-09"], now=NOW), 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM news_calendar_loads").fetchone()[0], 0)

    def cover(self, events):
        lr.load_news_events(self.conn, events, source="faireconomy-ff-weekly", range_from=NOW,
                            range_to="2026-12-15T00:00:00Z", now=NOW)

    def test_cross_check_flags_both_directions_and_quiet_when_equal(self):
        oc.load_official(self.conn, ICS, ["2026-12-09"], now=NOW)
        self.cover([{"ts_utc": "2026-12-10T13:30:00Z", "name": "CPI m/m", "currency": "USD", "impact": "high"},
                    {"ts_utc": "2026-12-04T13:30:00Z", "name": "Non-Farm Employment Change", "currency": "USD", "impact": "high"},
                    {"ts_utc": "2026-12-11T13:30:00Z", "name": "PPI m/m", "currency": "USD", "impact": "high"},
                    {"ts_utc": "2026-12-09T19:00:00Z", "name": "Federal Funds Rate", "currency": "USD", "impact": "high"}])
        self.assertEqual(oc.cross_check(self.conn, now=NOW), [])

    def test_disagreement_raises_alert(self):
        oc.load_official(self.conn, ICS, [], now=NOW)
        self.cover([{"ts_utc": "2026-12-11T13:30:00Z", "name": "CPI m/m", "currency": "USD", "impact": "high"}])
        issues = oc.cross_check(self.conn, now=NOW)
        self.assertTrue(any("does not" in i for i in issues))
        self.assertGreaterEqual(self.conn.execute("SELECT COUNT(*) FROM alerts WHERE source='official_calendar'").fetchone()[0], 1)

    def test_no_weekly_coverage_means_no_check(self):
        oc.load_official(self.conn, ICS, [], now=NOW)
        self.assertEqual(oc.cross_check(self.conn, now=NOW), [])


if __name__ == "__main__":
    unittest.main()
