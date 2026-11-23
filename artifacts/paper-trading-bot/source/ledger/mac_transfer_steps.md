# Moving the bots to a Mac (or any new machine)

Goal: everything the bots did so far comes with you, and they continue as if nothing happened.

## The one rule that makes this work
Everything the bots write or learn lives in ONE data folder (see bot_paths.py): the ledger, logs, the bots' thoughts (every prompt and answer), reports, CSV exports, notes and settings. The backup takes that whole folder plus the code, so nothing is left behind. If you add a new kind of file, put it under that folder.
To unpack on the new machine: `python3 backup_ledger.py --restore <bundle> --into <new empty folder>`. It verifies every file and the ledger before it finishes, and it never overwrites existing files.

## What has to move
- The ledger database (money, orders, fills, logs, predictions, scorecards). This is the bots' memory.
- The code (keep it in a private git repository so it is always recoverable).
- Settings (the config file or environment variables, with no secrets in it).
- Secrets (API keys, passwords). Never put these in a backup or in git. Re-enter them on the new machine from your password manager.
- The newest chain head (the last hash on record, from the backup manifest or your separate copy).

## Planned move
1. Pause all bots (the Pause all bots button). Wait until nothing is mid-order. Note any open positions.
2. Make a final backup: `python3 backup_ledger.py --db ledger.db --out backups`. Note the chain head it prints.
3. Copy the backup folder, the code and the settings to the Mac. Check the chain head again on the Mac copy.
4. On the Mac, install the app and its tools (Docker with Apple Silicon support if you use it). Re-enter the secrets.
5. Restore: put the backup in place as the ledger database. Verify the chain with the head from step 2. They must match. If they don't, stop and do not run anything.
6. Start the Mac in paper or watch-only mode first. Compare its ledger with the broker's records (reconciliation). Open positions and balances must agree.
7. Run old and new side by side for a few days, with only ONE of them allowed to place real orders. Never let two copies trade the same account at the same time.
8. When the Mac has matched for the agreed time, give it the live go-ahead again, and retire the old machine. Keep the final backup for at least a month.

## If the old machine is already dead or unreachable
1. Take the newest backup from your second location (not from the dead machine).
2. Restore it on any machine. Check the chain, and compare its newest hash with the manifest. If the copy is behind, you know how much is missing.
3. Start paused. Reconcile with the broker's records to fill the gap since the last backup, and log each correction as a new entry (never edit old ones).
4. Resume only when the ledger agrees with the broker.

## Rules that always hold
- A restore is never a one-click button. It needs these steps and your go-ahead.
- Live accounts need the go-ahead again after any move.
- Save copies off the machine, test a restore at least monthly, and keep the chain head somewhere separate.

Note (2026-11-13): improvement notes live in the ledger database, so they come across in the same backup bundle. Open notes are still open after a restore.

Note (2026-11-14): your own full backup and a shareable copy are different things. The full backup is for you and keeps everything. A shareable copy is for someone else: code and what the bots learned, never your ledger, accounts or keys.
