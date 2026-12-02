"""Read-only, network-free prediction reports. No initialization of on-disk databases."""
import os
import sqlite3
import urllib.parse

import predictions


def report_lines(conn, *, now=None):
    aggregate = predictions.calibration_stats(conn)
    lines = ["Shadow prediction research (paper only; no orders)",
             f"Resolved independent event IDs across all students: {aggregate['n_independent_events']}",
             "Student scorecards (separate categories and time windows):"]
    records = [r for _, r in predictions._records(conn, "predictions")
               if r.get("record_type") == "prediction"]
    if not records:
        lines.append("  No student predictions recorded. Insufficient data.")
    for student in sorted({r["student"] for r in records}):
        stats = predictions.calibration_stats(conn, student=student)
        score = "not available" if stats["brier_score"] is None else f"{stats['brier_score']:.4f}"
        unscored = sum(r["student"] == student and r["prob"] is None for r in records)
        lines.append(f"  {student}: {stats['n_predictions']} scored forecasts, "
                     f"{stats['n_independent_events']} independent resolved events; Brier {score}; "
                     f"{stats['verdict']}; {unscored} insufficient-data passes (unscored).")
        for platform, values in sorted(stats["per_platform"].items()):
            lines.append(f"    {platform}: after-fee shadow P&L ${values['paper_pnl_cents'] / 100:.2f}")
    lines.append("Owner-entered venue Rule Sheets:")
    pairs = {(r["platform"], r["market_type"]) for _, r in predictions._records(conn, "venue_rules")}
    pairs.update((r["platform"], r["market_type"]) for r in records if r["platform"] != "unassigned")
    if not pairs:
        lines.append("  None recorded; all venue rules are missing until the owner enters them.")
    for platform, market in sorted(pairs):
        rules = predictions.get_venue_rules(conn, platform, market)
        status = predictions.rules_status(conn, platform, market, now=now)
        checked = rules["rules_checked_on"] if rules else "never"
        lines.append(f"  {platform} / {market}: {status} (owner checked: {checked})")
    lines.append("No network calls made. Unresolved forecasts are not scored. No evidence of proven edge.")
    return lines


def report(path, *, now=None):
    import postgres_storage
    if postgres_storage.enabled():
        import setup_paper
        conn = setup_paper.init_db(path)
        try:
            conn.begin(read_only=True)
            lines = report_lines(conn, now=now)
            return [line.replace("No network calls made.", "No external market-data calls made.") for line in lines]
        finally:
            conn.close()
    if not os.path.isfile(path):
        return ["Shadow prediction research (paper only; no orders)",
                "No ledger database found. No student predictions or venue Rule Sheets recorded.",
                "Insufficient data. No database created and no network calls made."]
    uri = "file:" + urllib.parse.quote(os.path.abspath(path), safe="/") + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='log_events'").fetchone():
            return ["Shadow prediction research (paper only; no orders)",
                    "Empty database: no student predictions or venue Rule Sheets. Insufficient data.",
                    "No database changes and no network calls made."]
        return report_lines(conn, now=now)
    finally:
        conn.close()
