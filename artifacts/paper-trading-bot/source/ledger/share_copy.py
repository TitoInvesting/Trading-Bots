"""Shareable copy of the app (2026-11-14).

Tito may hand a copy of the app to someone else. What should travel is what the bots LEARNED,
not his money. A shareable copy therefore holds:
  - the code (no secrets, ever)
  - a learning snapshot: per-strategy scorecard numbers (trades, win rate, risk/reward, Sharpe,
    t-stat, variants tested) and the lessons from finished improvement notes, with dollar amounts
    and account names removed
  - optionally, the bots' thoughts (anonymized the same way)
  - optionally, a read-only ARCHIVE of the full ledger history, kept in archive/ and never loaded
    into the new owner's live ledger
It never holds: the live ledger, accounts, limits, withdrawals, payouts, settings, or keys.
The new owner starts with a fresh, empty ledger. Their copy of the learning is advice only and
never counts toward their own go-live review.
"""
import glob
import hashlib
import json
import os
import re
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timezone

import backup_ledger as bl

_MONEY = re.compile(r"[-+]?\$\s?[\d,]+(?:\.\d+)?(?:\s?[kKmM])?")
_SECRET = re.compile(
    r"(AIza[0-9A-Za-z_\-]{20,}|sk-[A-Za-z0-9_\-]{16,}|AKIA[0-9A-Z]{16}|"
    r"(?i:(api[_-]?key|secret|passphrase|password|token))\s*[=:]\s*\S+)")


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def anonymize(text, account_names=()):
    """Remove dollar amounts, account names and anything that looks like a secret."""
    if not isinstance(text, str):
        return text
    text = _SECRET.sub("[removed]", text)
    text = _MONEY.sub("[amount]", text)
    for name in sorted(filter(None, account_names), key=len, reverse=True):
        text = re.sub(re.escape(name), "[account]", text, flags=re.I)
    return text


def learning_snapshot(conn, include_lessons=True, now=None):
    names = [r[0] for r in conn.execute("SELECT name FROM accounts")]
    rows = conn.execute(
        "SELECT s.name, s.variant_label, c.market, c.market_condition, c.n_trades, c.win_rate, "
        "c.avg_risk_reward, c.sharpe, c.t_stat, c.variants_tested FROM scorecards c "
        "JOIN strategies s ON s.id = c.strategy_id "
        "WHERE c.id IN (SELECT MAX(id) FROM scorecards GROUP BY strategy_id, market, "
        "COALESCE(market_condition, '')) ORDER BY s.name, c.market").fetchall()
    keys = ("strategy", "variant_label", "market", "market_condition", "n_trades", "win_rate",
            "avg_risk_reward", "sharpe", "t_stat", "variants_tested")
    snap = {"version": 1, "created_ts": now or _now(),
            "note": "What the previous owner's bots learned. Advice only. No money amounts or accounts.",
            "scorecards": [dict(zip(keys, r)) for r in rows], "lessons": []}
    if include_lessons:
        for area, title, what, sug in conn.execute(
                "SELECT area, title, what_happened, suggested_change FROM improvement_notes_current "
                "WHERE status = 'done' ORDER BY id"):
            snap["lessons"].append({"area": area, "title": anonymize(title, names),
                                    "what_happened": anonymize(what, names),
                                    "suggested_change": anonymize(sug, names)})
    return snap


def _anonymized_thoughts(src_dir, names, tmp):
    out = []
    for path in sorted(glob.glob(os.path.join(src_dir, "**", "*.jsonl"), recursive=True)):
        rel = os.path.relpath(path, src_dir)
        dest = os.path.join(tmp, "thoughts", rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(path) as f, open(dest, "w") as g:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                g.write(json.dumps({k: (anonymize(v, names) if isinstance(v, str) else v)
                                    for k, v in rec.items()}) + "\n")
        out.append((dest, "thoughts/" + rel.replace(os.sep, "/")))
    return out


README = """SHAREABLE COPY - READ FIRST

This is a copy of the trading bots app and what its bots learned.

What is inside: the code, learning/learning_snapshot.json (what the bots learned: scorecard numbers
and lessons, with money amounts and account names removed), and optionally anonymized thoughts and a
read-only archive of the previous owner's history.

What is NOT inside: the live ledger, accounts, limits, withdrawals, payouts, settings, passwords or keys.

How to start:
1. Create a NEW empty ledger from ledger_schema.sql. Do not reuse anyone else's ledger.
2. Enter your own keys and settings on your own machine.
3. Load the learning with share_copy.load_learning. It is advice only and never counts toward your
   own go-live review: your bots must earn their own results first.
4. If archive/ exists, it is the previous owner's history for reading only. Never load it into your ledger.
5. Add your own prop firm accounts and re-read each firm's rules yourself.
"""


def make_share_copy(db_path, out_dir, code_paths, *, thoughts_dir=None, include_lessons=True,
                    include_thoughts=True, include_history_archive=True, now=None):
    """Build the shareable bundle. Returns {path, files, excluded}.

    Lessons, anonymized thoughts and the read-only history archive are ON by default (Tito, 2026-11-14);
    each can be switched off. The archive is the full ledger with real account names and amounts, unlike
    the anonymized lessons and thoughts, so switch it off for anyone who should not see the history."""
    os.makedirs(out_dir, exist_ok=True)
    stamp = (now or _now()).replace(":", "").replace("-", "")
    path = bl._unique(os.path.join(out_dir, f"share-copy-{stamp}.tar.gz"))
    src = sqlite3.connect(db_path)
    try:
        snap = learning_snapshot(src, include_lessons=include_lessons, now=now)
        names = [r[0] for r in src.execute("SELECT name FROM accounts")]
    finally:
        src.close()
    files, skipped = {}, []
    with tempfile.TemporaryDirectory() as tmp, tarfile.open(path, "w:gz") as tar:
        def add(real, arc):
            files[arc] = bl._sha256(real)
            tar.add(real, arcname=arc)
        snap_path = os.path.join(tmp, "learning_snapshot.json")
        with open(snap_path, "w") as f:
            json.dump(snap, f, indent=1)
        add(snap_path, "learning/learning_snapshot.json")
        readme = os.path.join(tmp, "README_FIRST.txt")
        with open(readme, "w") as f:
            f.write(README)
        add(readme, "README_FIRST.txt")
        for base in code_paths:
            targets = []
            if os.path.isfile(base):
                targets.append(base)
            else:
                for d, dirs, ns in os.walk(base):
                    dirs[:] = [x for x in dirs if x not in bl.SKIP_DIRS]
                    targets += [os.path.join(d, n) for n in ns]
            for full in targets:
                name = os.path.basename(full)
                if bl._is_secret(name):
                    skipped.append(name)
                    continue
                if name.endswith((".db", ".db-wal", ".db-shm", ".db-journal", ".pyc")):
                    continue                                   # no database ever travels as code
                rel = os.path.relpath(full, os.path.dirname(base) if os.path.isdir(base) else os.path.dirname(full))
                add(full, "code/" + rel.replace(os.sep, "/"))
        if include_thoughts and thoughts_dir and os.path.isdir(thoughts_dir):
            for real, arc in _anonymized_thoughts(thoughts_dir, names, tmp):
                add(real, arc)
        if include_history_archive:
            dest = os.path.join(tmp, "previous_owner_history.db")
            bl._copy_db(db_path, dest)
            add(dest, "archive/previous_owner_history.db")
        manifest = {"kind": "share-copy", "created_ts": now or _now(), "files": files,
                    "contains_live_ledger": False, "contains_history_archive": include_history_archive,
                    "contains_thoughts": bool(include_thoughts), "secrets_not_included": sorted(set(skipped))}
        mpath = os.path.join(tmp, "MANIFEST.json")
        with open(mpath, "w") as f:
            json.dump(manifest, f, indent=1)
        tar.add(mpath, arcname="MANIFEST.json")
    return {"path": path, "files": sorted(files), "excluded": sorted(set(skipped))}


def verify_share_copy(path):
    """Checksums match and no live ledger or secret file is inside. Returns (ok, problems)."""
    problems = []
    with tarfile.open(path, "r:gz") as tar:
        manifest = json.load(tar.extractfile("MANIFEST.json"))
        for arc, digest in manifest["files"].items():
            h = hashlib.sha256()
            member = tar.extractfile(arc)
            for chunk in iter(lambda: member.read(1 << 20), b""):
                h.update(chunk)
            if h.hexdigest() != digest:
                problems.append("changed: " + arc)
        for name in tar.getnames():
            if bl._is_secret(os.path.basename(name)):
                problems.append("secret file inside: " + name)
            if name.endswith((".db", ".db-wal")) and not name.startswith("archive/"):
                problems.append("database outside archive: " + name)
        if manifest.get("contains_live_ledger"):
            problems.append("manifest says a live ledger is inside")
    return (not problems), problems


def load_learning(conn, snapshot, source_label, now=None):
    """Load a snapshot (dict or path) into this ledger as advice. Returns rows added."""
    if isinstance(snapshot, str):
        with open(snapshot) as f:
            snapshot = json.load(f)
    ts, n = now or _now(), 0
    for s in snapshot.get("scorecards", []):
        conn.execute(
            "INSERT INTO inherited_learning (loaded_ts, source_label, strategy, variant_label, market, "
            "market_condition, n_trades, win_rate, avg_risk_reward, sharpe, t_stat, variants_tested) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (ts, source_label, s["strategy"], s.get("variant_label"), s["market"], s.get("market_condition"),
             s["n_trades"], s.get("win_rate"), s.get("avg_risk_reward"), s.get("sharpe"), s.get("t_stat"),
             s.get("variants_tested", 1)))
        n += 1
    for l in snapshot.get("lessons", []):
        conn.execute("INSERT INTO inherited_lessons (loaded_ts, source_label, area, title, what_happened, "
                     "suggested_change) VALUES (?,?,?,?,?,?)",
                     (ts, source_label, l["area"], l["title"], l["what_happened"], l.get("suggested_change")))
        n += 1
    conn.commit()
    return n
