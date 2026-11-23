"""Backups of the bots (updated 2026-11-13).

Two levels:
  backup()             the ledger database only (fast, small; fine to run often)
  backup_everything()  ONE file with the database, settings, code and any extra folders you name.
                       This is what the app's "Save a copy now" button runs.

Run:
  python3 backup_ledger.py --db ledger.db --out backups
  python3 backup_ledger.py --db ledger.db --out backups --everything --config config/ --code . --extra notes/

Every copy is checked: the ledger's hash chain must verify and every file's checksum is recorded.
Each run appends the newest chain head to manifest.jsonl. Keep that file, or at least the newest head,
somewhere separate: a restored copy must match it, or you know entries are missing.

SECRETS ARE NEVER SAVED. Files named like .env*, *.key, *.pem, *secret*, *credential*, id_rsa* are
skipped on purpose (a backup folder with live keys in it is a way to lose money). Their names are
listed in the bundle's MANIFEST.json so you know what to re-enter on a new machine.

This does not copy anything off the machine. Send the backup folder to a second place, or one failure
takes both the app and its backups.
"""
import argparse
import fnmatch
import glob
import hashlib
import json
import os
import sqlite3
import sys
import tarfile
import tempfile
from datetime import datetime, timezone

import ledger_chain as lc

SECRET_PATTERNS = (".env*", "*.key", "*.pem", "*.p12", "*secret*", "*credential*", "id_rsa*")
SKIP_DIRS = {"__pycache__", ".git", "node_modules", ".venv"}

RESTORE_TEXT = """HOW TO RESTORE THIS BACKUP
1. Pause everything. Do not restore over a running app.
2. Unpack it with:  python3 backup_ledger.py --restore <this file> --into <new empty folder>
   It checks every file and the ledger, and refuses to touch a folder that already has files.
   Afterwards: db/ledger.db is the ledger, data/ holds thoughts, logs, reports, CSV exports, notes and
   settings, code/ is the app, config/ and extra/ hold anything else you listed.
3. Run verify_bundle (backup_ledger.py) on this file, and compare MANIFEST.json's chain_head with the
   head you stored separately. They must match. If they do not, entries are missing: stop and reconcile.
4. Re-enter the secrets listed under secrets_not_included from your password manager.
5. Start paused. Reconcile the ledger with the broker's records before anything trades.
6. Live accounts need your go-ahead again.
Full steps: mac_transfer_steps.md
"""


def _stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _unique(path):
    base, ext = path, ""
    for e in (".tar.gz", ".db"):
        if path.endswith(e):
            base, ext = path[: -len(e)], e
    n, candidate = 1, path
    while os.path.exists(candidate):
        candidate = f"{base}-{n}{ext}"
        n += 1
    return candidate


def _copy_db(db_path, dest):
    """Copy with SQLite's backup API (a plain file copy of a live database can come out broken)."""
    src = lc.open_db(db_path)
    try:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _append_manifest(out_dir, record):
    with open(os.path.join(out_dir, "manifest.jsonl"), "a") as m:
        m.write(json.dumps(record) + "\n")


def _prune(out_dir, pattern, keep):
    files = sorted(glob.glob(os.path.join(out_dir, pattern)))
    for old in files[:-keep] if keep > 0 else []:
        os.remove(old)


def verify_backup(path, expected_head=None):
    """Database copy: return (ok, chain_head)."""
    conn = lc.open_db(path)
    try:
        ok, _ = lc.verify_chain(conn, expected_head=expected_head)
        return ok, lc.chain_head(conn)
    finally:
        conn.close()


def backup(db_path, out_dir, keep=60):
    """Database-only backup. Returns (path, chain_head)."""
    os.makedirs(out_dir, exist_ok=True)
    dest = _unique(os.path.join(out_dir, f"ledger-{_stamp()}.db"))
    _copy_db(db_path, dest)
    ok, head = verify_backup(dest)
    if not ok:
        os.rename(dest, dest + ".BAD")
        raise RuntimeError(f"backup failed its hash-chain check and was set aside as {dest}.BAD")
    _append_manifest(out_dir, {"file": os.path.basename(dest), "made": _stamp(), "chain_head": head})
    _prune(out_dir, "ledger-*.db", keep)
    return dest, head


def _is_secret(name):
    lower = name.lower()
    return any(fnmatch.fnmatch(lower, p) for p in SECRET_PATTERNS)


def _under(full, exclude):
    return any(full == e or full.startswith(e + os.sep) for e in exclude)


def _collect(label, paths, skipped, exclude=(), flat=False):
    members = []
    for p in paths:
        p = os.path.abspath(p)
        if os.path.isfile(p):
            items = [(os.path.basename(p), p)]
        else:
            items = []
            base = "" if flat else (os.path.basename(p.rstrip(os.sep)) or "root")
            for root, dirs, files in os.walk(p):
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
                for f in files:
                    if f.endswith(".pyc"):
                        continue
                    full = os.path.join(root, f)
                    items.append((os.path.join(base, os.path.relpath(full, p)), full))
        for arc, full in items:
            if _under(os.path.abspath(full), exclude):
                continue
            if _is_secret(os.path.basename(full)):
                skipped.append(os.path.basename(full))
            else:
                members.append((f"{label}/{arc}", full))
    return members


def verify_bundle(path, expected_head=None):
    """Check a bundle: every file's checksum, the ledger's hash chain, and the head. Returns (ok, head)."""
    with tarfile.open(path, "r:gz") as tar:
        manifest = json.load(tar.extractfile("MANIFEST.json"))
        for arc, digest in manifest["files"].items():
            h = hashlib.sha256()
            member = tar.extractfile(arc)
            for chunk in iter(lambda: member.read(1 << 20), b""):
                h.update(chunk)
            if h.hexdigest() != digest:
                return False, None
        with tempfile.TemporaryDirectory() as tmp:
            dbfile = os.path.join(tmp, "ledger.db")
            with open(dbfile, "wb") as out:
                out.write(tar.extractfile("db/ledger.db").read())
            ok, head = verify_backup(dbfile, expected_head=expected_head)
    return (ok and head == manifest["chain_head"]), head


def backup_everything(db_path, out_dir, config_paths=(), code_paths=(), extra_paths=(), keep=30,
                      data_root=None):
    """One file with EVERYTHING: the database, the whole data root (see bot_paths.py: thoughts, logs,
    reports, CSV exports, notes, settings), the code and any extras. Secrets are left out and listed by name.

    The live database file is never copied raw; a safe, checked copy is made instead. The backup folder
    itself is skipped if it sits inside the data root.

    Returns {"path", "chain_head", "files", "secrets_not_included"}.
    """
    os.makedirs(out_dir, exist_ok=True)
    stamp = _stamp()
    skipped = []
    with tempfile.TemporaryDirectory() as tmp:
        db_copy = os.path.join(tmp, "ledger.db")
        _copy_db(db_path, db_copy)
        ok, head = verify_backup(db_copy)
        if not ok:
            raise RuntimeError("the ledger failed its hash-chain check, so no bundle was made")
        members = [("db/ledger.db", db_copy)]
        members += _collect("config", config_paths, skipped)
        members += _collect("code", code_paths, skipped)
        members += _collect("extra", extra_paths, skipped)
        if data_root:
            live = os.path.abspath(db_path)
            exclude = [os.path.abspath(out_dir), live, live + "-wal", live + "-shm", live + "-journal"]
            members += _collect("data", [data_root], skipped, exclude, flat=True)
        manifest ={"made": stamp, "chain_head": head,
                    "files": {arc: _sha256(full) for arc, full in members},
                    "secrets_not_included": sorted(set(skipped))}
        mpath, rpath = os.path.join(tmp, "MANIFEST.json"), os.path.join(tmp, "RESTORE.txt")
        with open(mpath, "w") as f:
            json.dump(manifest, f, indent=2, sort_keys=True)
        with open(rpath, "w") as f:
            f.write(RESTORE_TEXT)
        dest = _unique(os.path.join(out_dir, f"bot-backup-{stamp}.tar.gz"))
        with tarfile.open(dest, "w:gz") as tar:
            for arc, full in members:
                tar.add(full, arcname=arc)
            tar.add(mpath, arcname="MANIFEST.json")
            tar.add(rpath, arcname="RESTORE.txt")
    ok, _ = verify_bundle(dest)
    if not ok:
        os.rename(dest, dest + ".BAD")
        raise RuntimeError(f"the bundle failed its own check and was set aside as {dest}.BAD")
    _append_manifest(out_dir, {"file": os.path.basename(dest), "made": stamp, "chain_head": head,
                               "kind": "bundle", "files": len(members)})
    _prune(out_dir, "bot-backup-*.tar.gz", keep)
    return {"path": dest, "chain_head": head, "files": len(members),
            "secrets_not_included": manifest["secrets_not_included"]}


def restore_bundle(bundle_path, dest_dir):
    """Unpack a bundle into a NEW, empty folder and check the result. Never overwrites anything.

    Layout after restoring: db/ledger.db (the ledger), data/ (thoughts, logs, reports, exports, notes,
    settings), config/, code/, extra/. Returns {"chain_head", "files"}. Raises if anything is off.
    """
    ok, head = verify_bundle(bundle_path)
    if not ok:
        raise RuntimeError("this bundle failed its checks; nothing was restored")
    if os.path.exists(dest_dir) and os.listdir(dest_dir):
        raise RuntimeError("the destination folder is not empty; restore only into a new, empty folder")
    os.makedirs(dest_dir, exist_ok=True)
    root = os.path.abspath(dest_dir)
    with tarfile.open(bundle_path, "r:gz") as tar:
        manifest = json.load(tar.extractfile("MANIFEST.json"))
        for m in tar.getmembers():
            target = os.path.abspath(os.path.join(root, m.name))
            if not (m.isfile() and target.startswith(root + os.sep)):
                raise RuntimeError(f"unsafe or unexpected entry in bundle: {m.name}")
        try:
            tar.extractall(root, filter="data")      # refuses links, odd permissions, paths outside root
        except TypeError:                            # older Python without the filter argument
            tar.extractall(root)
    for arc, digest in manifest["files"].items():
        if _sha256(os.path.join(root, arc)) != digest:
            raise RuntimeError(f"restored file does not match its checksum: {arc}")
    ok, head = verify_backup(os.path.join(root, "db", "ledger.db"), expected_head=manifest["chain_head"])
    if not ok:
        raise RuntimeError("the restored ledger failed its hash-chain check")
    return {"chain_head": head, "files": len(manifest["files"])}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Back up the bots' ledger (and optionally everything else).")
    ap.add_argument("--db")
    ap.add_argument("--out")
    ap.add_argument("--data-root", help="the folder that holds everything the bots keep (bot_paths.py)")
    ap.add_argument("--restore", help="a bundle to unpack")
    ap.add_argument("--into", help="new, empty folder to restore into")
    ap.add_argument("--keep", type=int, default=None)
    ap.add_argument("--everything", action="store_true", help="bundle database + settings + code + extras")
    ap.add_argument("--config", action="append", default=[])
    ap.add_argument("--code", action="append", default=[])
    ap.add_argument("--extra", action="append", default=[])
    args = ap.parse_args()
    try:
        if args.restore:
            if not args.into:
                ap.error("--restore needs --into")
            r = restore_bundle(args.restore, args.into)
            print("restored:", r["files"], "files; chain head", r["chain_head"])
            sys.exit(0)
        if not (args.db and args.out):
            ap.error("--db and --out are required")
        if args.everything:
            r = backup_everything(args.db, args.out, args.config, args.code, args.extra,
                                  keep=args.keep or 30, data_root=args.data_root)
            print("bundle ok:", r["path"])
            print("files saved:", r["files"])
            print("chain head:", r["chain_head"])
            if r["secrets_not_included"]:
                print("NOT saved (re-enter on a new machine):", ", ".join(r["secrets_not_included"]))
        else:
            path, head = backup(args.db, args.out, keep=args.keep or 60)
            print("backup ok:", path)
            print("chain head:", head)
    except Exception as exc:
        print("BACKUP FAILED:", exc, file=sys.stderr)
        sys.exit(1)
