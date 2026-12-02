"""Paper-research operations: read-only digests, alert-only watchers, manual impact records.

There is no scheduler, rule editor, broker connection, or automatic action here.
Override impacts are owner-supplied counterfactuals, never additional trading P&L.
"""
import contextlib
import hashlib
import ipaddress
import json
import os
import sqlite3
import urllib.parse
import urllib.request

import alerts
import improvement_notes as imp
import money_made
import predictions
import scorecards
import spend
from expansion_markets import _utc, _stamp, _integer


def _log(conn, actor, kind, reasoning, data, now):
    with conn:
        cur = conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning, detail) VALUES (?,?,?,?,?)",
                           (_stamp(now), actor, kind, imp.scrub(reasoning),
                            json.dumps(data, allow_nan=False)))
    return cur.lastrowid


def log_override(conn, *, account_id=None, action, bot_would_have_cents, actual_cents, reason, now=None):
    if action not in ("pause", "skip", "resize", "manual_exit", "other"):
        raise ValueError("unsupported override action")
    if not _integer(bot_would_have_cents) or not _integer(actual_cents):
        raise ValueError("override results must be signed integer cents")
    if account_id is not None and (not _integer(account_id, 1) or
                                  not conn.execute("SELECT 1 FROM accounts WHERE id=?", (account_id,)).fetchone()):
        raise ValueError("unknown account_id")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("an override needs a reason")
    return _log(conn, "override_scorecard", "note", "Owner-recorded override counterfactual",
                dict(record_type="human_override", account_id=account_id, action=action,
                     bot_would_have_cents=bot_would_have_cents, actual_cents=actual_cents,
                     impact_cents=actual_cents - bot_would_have_cents, reason=imp.scrub(reason)), now)


def override_summary(conn):
    result = dict(count=0, helped=0, hurt=0, neutral=0, net_impact_cents=0)
    for (detail,) in conn.execute(
            "SELECT detail FROM log_events WHERE actor='override_scorecard' AND kind='note' ORDER BY id"):
        record = json.loads(detail)
        if record.get("record_type") != "human_override":
            continue
        impact = record["impact_cents"]
        if not _integer(impact):
            raise ValueError("invalid recorded override impact")
        result["count"] += 1
        result["helped" if impact > 0 else "hurt" if impact < 0 else "neutral"] += 1
        result["net_impact_cents"] += impact
    return result


def _public_url(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("rule pages must be public HTTPS URLs without credentials")
    host = parsed.hostname.lower()
    if host == "localhost" or host.endswith((".localhost", ".local")):
        raise ValueError("rule pages must use public hosts")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise ValueError("rule pages must not use private addresses")
    return parsed


def _fetch(url):
    _public_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": "PaperRuleWatcher/1.0"}, method="GET")
    with urllib.request.urlopen(req, timeout=15) as response:
        _public_url(response.geturl())
        content = response.read(2_000_001)
        if len(content) > 2_000_000:
            raise ValueError("rule page exceeds size limit")
        return content.decode("utf-8")


def check_rule_pages(conn, pages, *, fetch=None, now=None, notify=None):
    """URL hashes identify exact configured URLs; query strings are never stored/displayed.

    Hash raw normalized page text, but persist only hashes and scrubbed labels, not
    untrusted page content. Baselines and changes append; unchanged pages do not write.
    Network errors preserve the last successful baseline and log no response body.
    """
    timestamp = _stamp(now)
    results = []
    for page in pages:
        name, url = page.get("name"), page.get("url")
        key = hashlib.sha256(str(url).encode("utf-8")).hexdigest()
        label = imp.scrub(name) if isinstance(name, str) and name.strip() else "Unnamed rule page"
        display_url = "(invalid public URL)"
        try:
            parsed = _public_url(url)
            display_url = imp.scrub(urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", "")))
            text = (fetch or _fetch)(url)
            if not isinstance(text, str) or not text.strip():
                raise ValueError("empty rule page")
            digest = hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()
        except Exception as error:
            _log(conn, "rule_watcher", "error", "Rule page fetch failed; owner rules unchanged",
                 dict(record_type="rule_page_error", url_hash=key, url=display_url, name=label,
                      error_type=type(error).__name__), timestamp)
            results.append(dict(name=label, url=display_url, status="error"))
            continue
        previous = None
        for (detail,) in conn.execute(
                "SELECT detail FROM log_events WHERE actor='rule_watcher' AND kind='config_change' ORDER BY id"):
            record = json.loads(detail)
            if record.get("url_hash") == key:
                previous = record["content_hash"]
        status = "baseline" if previous is None else "unchanged" if previous == digest else "changed"
        if status != "unchanged":
            row_id = _log(conn, "rule_watcher", "config_change", "Rule page " + status,
                          dict(record_type="rule_page_hash", url_hash=key, url=display_url,
                               name=label, content_hash=digest, previous_hash=previous), timestamp)
            if status == "changed":
                detail = (f"{label}: {display_url} changed. Re-read the official page and manually update "
                          "your owner Rule Sheet if needed. No rules were automatically changed.")
                imp.add_note(conn, source="rule_watcher", area="risk", severity="attention",
                             title="Re-read changed rules: " + label, what_happened=detail,
                             suggested_change="Owner must verify changes and manually update the Rule Sheet.",
                             evidence={"log_event_ids": [row_id]}, now=timestamp)
                alerts.raise_alert(conn, source="rule_watcher", severity="attention",
                                   title="Rule page changed: " + label, detail=detail,
                                   dedupe_key="rule-watcher:" + key, quiet_hours=24, now=timestamp, notify=notify)
        results.append(dict(name=label, url=display_url, status=status))
    return results


def _backup_info(folder):
    if folder is None:
        return "Backup folder not provided; last backup not checked."
    try:
        last = None
        with open(os.path.join(folder, "manifest.jsonl"), encoding="utf-8") as file:
            for line in file:
                if line.strip():
                    last = line
        if last is None:
            return "No backup records found."
        record = json.loads(last)
        return (f"Last recorded backup: {record.get('made', 'unknown time')}; "
                f"file {record.get('file', record.get('files', 'not named'))}. "
                "Manifest record only; restoration and integrity were not re-tested.")
    except FileNotFoundError:
        return "No backup manifest found."
    except (OSError, ValueError, AttributeError):
        return "Backup manifest could not be read; verify the backups manually."


def _digest_text(conn, now, backup_dir):
    lines = [f"# Weekly trading bots digest — {now.date().isoformat()}",
             "", "Paper research only. No live execution is connected. Results below are never combined.",
             "Trading results include realized P&L, fees and funding; not deposits or withdrawals.",
             "Seven days means today plus the preceding six days in America/Los_Angeles.", ""]
    totals = {}
    for label, modes in (("Paper / simulated", ("paper", "prop_sim")), ("Live", ("live",))):
        accounts = conn.execute("SELECT id, name FROM accounts WHERE mode IN (" +
                                ",".join("?" for _ in modes) + ") ORDER BY id", modes).fetchall()
        total = money_made.summary(conn, [a[0] for a in accounts], now=now)["totals"]
        totals[label] = total
        lines += [f"## {label} trading results",
                  f"Last 7 days: ${total['week'] / 100:,.2f}. All time: ${total['all'] / 100:,.2f}.",
                  f"Recorded accounts: {len(accounts)}. This is not a live-trading authorization.", "",
                  f"### {label} strategy scorecards"]
        if not accounts:
            lines.append("No accounts or closed trades recorded.")
        for aid, name in accounts:
            lines.append(f"Account: {imp.scrub(name)}")
            # compute may register strategy names; this connection is an isolated RAM snapshot.
            lines.extend(scorecards.report_lines(scorecards.compute(
                conn, account_id=aid, register=getattr(conn, "backend", None) != "postgres")))
        lines.append("")
    aggregate = predictions.calibration_stats(conn)
    lines += ["## Prediction students",
              f"Independent resolved event IDs across students: {aggregate['n_independent_events']}.",
              "Categories and BTC time windows remain separate; unresolved/unscored passes are not scored."]
    students = {record["student"] for _, record in predictions._records(conn, "predictions")
                if record.get("record_type") == "prediction"}
    if not students:
        lines.append("No predictions recorded; insufficient data.")
    for student in sorted(students):
        stats = predictions.calibration_stats(conn, student=student)
        brier = "unavailable" if stats["brier_score"] is None else f"{stats['brier_score']:.4f}"
        lines.append(f"{student}: {stats['n_independent_events']} independent resolved events, "
                     f"Brier {brier}; {stats['verdict']}.")
    open_notes = imp.open_count(conn)
    lines += ["", "## Improvements", f"Open improvement notes: {open_notes}.",
              "", "## Spending plan", *spend.lines(spend.status(conn, today=now.date())),
              "", "## Backups", _backup_info(backup_dir), "", "## Human override scorecard"]
    overrides = override_summary(conn)
    lines += [f"{overrides['count']} overrides: {overrides['helped']} helped, {overrides['hurt']} hurt, "
              f"{overrides['neutral']} neutral. Net counterfactual impact: ${overrides['net_impact_cents'] / 100:,.2f}.",
              "Override comparisons are owner estimates, not additional trading profit or proof of causation."]
    short = (f"Paper/simulated 7 days: ${totals['Paper / simulated']['week'] / 100:,.2f}; "
             f"live 7 days: ${totals['Live']['week'] / 100:,.2f} (separate). "
             f"Open improvement notes: {open_notes}. Paper research only; no live execution.")
    return imp.scrub("\n".join(lines) + "\n"), imp.scrub(short)


def generate_weekly_digest(conn, *, backup_dir=None, reports_dir=None, now=None, notify=None):
    """Read the source ledger without modifying it, even when strategies are unregistered."""
    if conn.in_transaction:
        raise ValueError("commit or roll back the caller's pending transaction before generating a digest")
    instant = _utc(now)
    if getattr(conn, "backend", None) == "postgres":
        conn.begin(read_only=True)
        try:
            text, short = _digest_text(conn, instant, backup_dir)
        finally:
            conn.rollback()
    else:
        with contextlib.closing(sqlite3.connect(":memory:")) as snapshot:
            conn.backup(snapshot)
            text, short = _digest_text(snapshot, instant, backup_dir)
    if notify is not None:
        try:
            notify(dict(title="Weekly trading bots digest", severity="info", detail=short))
        except Exception:
            text += "\nPhone summary could not be delivered; the report remains available locally.\n"
    path = None
    if reports_dir is not None:
        os.makedirs(reports_dir, exist_ok=True)
        path = os.path.join(reports_dir, f"weekly-{instant.date().isoformat()}.md")
        # Replacing this dated, generated report does not modify append-only ledger records.
        with open(path, "w", encoding="utf-8") as file:
            file.write(text)
    return dict(text=text, path=path)


def weekly_digest_from_path(path, *, reports_dir=None, backup_dir=None, now=None):
    """CLI helper: missing/empty paths use an ephemeral empty ledger, never initialize disk."""
    import setup_paper
    import postgres_storage
    if postgres_storage.enabled():
        with contextlib.closing(setup_paper.init_db(path)) as conn:
            return generate_weekly_digest(conn, reports_dir=reports_dir, backup_dir=None, now=now)
    if os.path.isfile(path):
        uri = "file:" + urllib.parse.quote(os.path.abspath(path), safe="/") + "?mode=ro"
        with contextlib.closing(sqlite3.connect(uri, uri=True)) as conn:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name='accounts'").fetchone():
                return generate_weekly_digest(conn, reports_dir=reports_dir, backup_dir=backup_dir, now=now)
    with contextlib.closing(setup_paper.init_db(":memory:")) as conn:
        result = generate_weekly_digest(conn, reports_dir=reports_dir, backup_dir=backup_dir, now=now)
    result["text"] += "\nNo initialized ledger found; the empty report used an in-memory database only.\n"
    if result["path"] is not None:
        with open(result["path"], "w", encoding="utf-8") as file:
            file.write(result["text"])
    return result
