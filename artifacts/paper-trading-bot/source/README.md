# Trading Bots: Complete Project (paper trading only)

Packed 2026-11-21. Nothing here moves real money.

## What is in this zip
- `ledger/`: ALL the code. 279 tests pass. Includes:
  - `ledger_schema.sql` (the database schema), `ledger_chain.py`, `circuit_breaker.py`, `lucid_rules.py`
  - bots, paper broker, runner, simulators, dashboard (Home, Decisions, Scorecards, Improvements, Your share, Accounts)
  - `start.sh` and `requirements.txt` (for Replit), `UI_PLAN.md`, `open_items.md` (running list of everything undone), `mac_transfer_steps.md`, `research_notes/`
- `docs/1-Master-Plan.md`: the Master Plan, saved 2026-11-21.

## Docs that live online (open in Claude, use the doc's Export menu to save as Word, PDF or Markdown)
- Ledger and Circuit Breaker Spec: https://claude.ai/artifact/HV6Kx4F2ueEntPWEXLyvK4
- Trading Bots: What To Do, Step by Step: https://claude.ai/artifact/DLgxRccD72ZyNw2u5i531A
- Replit: Setup Instructions: https://claude.ai/artifact/5uDgXSZXPByaUKpLoCEgwA
- Your To-Do List (only you can do these): https://claude.ai/artifact/TwtPFw1reeYYfxvhg47VJt
- Trading Bots Control Panel (picture mockup of the dashboard screens, sample data only, not runnable code): https://claude.ai/artifact/584n36o9oxzZUKHsQCGKcm
- Trading Bots Master Plan (live copy): https://claude.ai/artifact/PAoVMQvd1oZmWDwMdmQ8Ak

## Start here
1. Open the To-Do List doc, then the Replit doc.
2. Unzip this file in Replit. Run: bash ledger/start.sh
