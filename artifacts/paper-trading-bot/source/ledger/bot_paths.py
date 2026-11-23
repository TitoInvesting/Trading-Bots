"""One home for everything the bots keep (added 2026-11-13).

THE RULE: anything the bots write or learn lives under ONE data folder (the "data root"). Nothing important
lives anywhere else. That is what lets a single backup carry everything to a new machine.

    <data root>/
      db/          the ledger database (money, orders and their reasoning, fills, predictions, scorecards,
                   logs of events and errors)
      logs/        plain-text and structured logs
      thoughts/    the bots' thinking: every prompt and answer the model gave, one JSON line each
      reports/     weekly reports, audit reports, lessons the bots wrote down
      exports/     CSV and other exports (tax summaries, trade lists, scorecard history)
      notes/       strategy notes, study notes, news cache, anything else the bots keep
      config/      settings (never passwords or keys)

Secrets (API keys, passwords) are the one thing kept OUT of the data root and out of every backup.
"""
import json
import os
from datetime import datetime, timezone

LAYOUT = ("db", "logs", "thoughts", "reports", "exports", "notes", "config")


def ensure_layout(root):
    """Create the standard folders. Safe to run again."""
    for name in LAYOUT:
        os.makedirs(os.path.join(root, name), exist_ok=True)
    return root


def record_thought(root, agent, text, **meta):
    """Append what a bot thought or was asked to the thoughts log. Append-only: never edited afterwards.

    One file per month, one JSON line per entry, so the history stays easy to read and to back up.
    """
    now = datetime.now(timezone.utc)
    folder = os.path.join(root, "thoughts")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, now.strftime("%Y-%m") + ".jsonl")
    line = {"ts": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "agent": agent, "text": text}
    line.update(meta)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    return path
