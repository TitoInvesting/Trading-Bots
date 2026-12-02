"""Improvement notes (2026-11-13).

When a bot, the system or Tito thinks something should change (code, a strategy, data, cost,
risk, a screen), it writes a note here. Notes never change anything by themselves. Tito reads
them on the dashboard and, with the "Copy for AI" button, sends one to an AI chat as one
self-contained block of text. That text carries the note, the evidence rows it points to, and
the recent decisions around it, so a fresh AI session can pick it up cold.

Secrets are scrubbed from anything exported. Nothing here ever edits code or limits.
"""
import json
import re
from datetime import datetime, timezone

AREAS = ("code", "strategy", "data", "cost", "risk", "screen", "other")
SEVERITIES = ("info", "attention", "urgent")
STATUSES = ("open", "sent_to_claude", "done", "dismissed")

_SECRET = re.compile(
    r"(AIza[0-9A-Za-z_\-]{20,}|sk-[A-Za-z0-9_\-]{16,}|AKIA[0-9A-Z]{16}|"
    r"(?i:(api[_-]?key|secret|passphrase|password|token))\s*[=:]\s*\S+)")


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def scrub(text):
    """Replace anything that looks like a key or password. Applied on write and on export."""
    return _SECRET.sub("[removed: looks like a secret]", text) if isinstance(text, str) else text


def add_note(conn, *, source, area, severity, title, what_happened, suggested_change=None,
             account_id=None, evidence=None, now=None):
    if area not in AREAS:
        raise ValueError(f"area must be one of {AREAS}")
    if severity not in SEVERITIES:
        raise ValueError(f"severity must be one of {SEVERITIES}")
    if not title or not what_happened:
        raise ValueError("a note needs a title and what happened")
    cur = conn.execute(
        "INSERT INTO improvement_notes (ts, source, account_id, area, severity, title, what_happened, "
        "suggested_change, evidence) VALUES (?,?,?,?,?,?,?,?,?)",
        (now or _now(), source, account_id, area, severity, scrub(title), scrub(what_happened),
         scrub(suggested_change), scrub(json.dumps(evidence)) if evidence is not None else None))
    conn.commit()
    return cur.lastrowid


def set_status(conn, note_id, status, changed_by="user", comment=None, now=None):
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    if conn.execute("SELECT 1 FROM improvement_notes WHERE id = ?", (note_id,)).fetchone() is None:
        raise ValueError("no such note")
    conn.execute("INSERT INTO improvement_note_status (note_id, ts, status, changed_by, comment) "
                 "VALUES (?,?,?,?,?)", (note_id, now or _now(), status, changed_by, scrub(comment)))
    conn.commit()


def list_notes(conn, status="open"):
    """Newest first; urgent notes before others of the same day is left to the screen."""
    q = ("SELECT id, ts, source, account_id, area, severity, title, status FROM improvement_notes_current")
    args = ()
    if status:
        q += " WHERE status = ?"
        args = (status,)
    q += " ORDER BY id DESC"
    cols = ("id", "ts", "source", "account_id", "area", "severity", "title", "status")
    return [dict(zip(cols, r)) for r in conn.execute(q, args)]


def open_count(conn):
    return conn.execute("SELECT COUNT(*) FROM improvement_notes_current WHERE status = 'open'").fetchone()[0]


def export_for_claude(conn, note_id, now=None, mark_sent=True):
    """One self-contained text block for pasting into an AI chat. Marks the note sent."""
    row = conn.execute(
        "SELECT id, ts, source, account_id, area, severity, title, what_happened, suggested_change, "
        "evidence, status FROM improvement_notes_current WHERE id = ?", (note_id,)).fetchone()
    if row is None:
        raise ValueError("no such note")
    (nid, ts, source, acct, area, sev, title, what, suggestion, evidence, status) = row
    ev = json.loads(evidence) if evidence else {}
    lines = [
        "IMPROVEMENT NOTE FOR AI (from Tito's trading bots app)",
        "Rules: do not change code, limits or accounts without Tito's go-ahead. Explain in plain words.",
        "Hard limits (budget, loss limits, contract caps, pause) must stay in code, never in a model.",
        "",
        f"Note #{nid} | {ts} | from: {source} | area: {area} | severity: {sev} | status: {'Sent to AI' if status == 'sent_to_claude' else status}",
        f"Account: {acct if acct is not None else 'whole system'}",
        f"Title: {title}",
        f"What happened: {what}",
        f"Suggested change: {suggestion or '(none given)'}",
    ]
    ids = ev.get("log_event_ids") or []
    if ids:
        lines += ["", "Evidence (log events):"]
        for r in conn.execute(
                f"SELECT id, ts, actor, kind, reasoning, detail FROM log_events WHERE id IN "
                f"({','.join('?' * len(ids))}) ORDER BY id", ids):
            lines.append(f"- #{r[0]} {r[1]} {r[2]} [{r[3]}] {r[4] or ''} {r[5] or ''}")
    oids = ev.get("order_ids") or []
    if oids:
        lines += ["", "Evidence (orders):"]
        for r in conn.execute(
                f"SELECT id, ts, instrument, side, quantity, decision, refusal_reasons FROM orders WHERE id IN "
                f"({','.join('?' * len(oids))}) ORDER BY id", oids):
            lines.append(f"- #{r[0]} {r[1]} {r[2]} {r[3]} x{r[4]} -> {r[5]} {r[6] or ''}")
    recent = conn.execute(
        "SELECT ts, actor, kind, reasoning FROM log_events WHERE ts <= ? ORDER BY id DESC LIMIT 10",
        (ts,)).fetchall()
    if recent:
        lines += ["", "Recent log events before the note:"]
        lines += [f"- {r[0]} {r[1]} [{r[2]}] {r[3] or ''}" for r in recent]
    text = scrub("\n".join(lines))
    if mark_sent and status == "open":
        set_status(conn, nid, "sent_to_claude", "user", "copied for AI", now=now)
    return text
