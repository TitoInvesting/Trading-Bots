# Dashboard: what is built and what to add next (2026-11-21)

The picture mockup (the Design canvas) is only pictures with sample data. It is NOT code and cannot run on Replit.
The working dashboard is `dashboard.py` (start it with `python3 service.py dashboard`). Add to it one piece at a time.

## Mockup screen -> real dashboard
| Mockup screen | In the real dashboard | Status |
| --- | --- | --- |
| Home (paper / live) | `/` : banner, pause and resume, accounts, money made | Built (one long page) |
| Controls | Cards on `/`: backups, spending, add-account readiness, improvement notes | Built |
| Account / Account LIVE | `/account/<id>`: money made today / 7 days / month / all time, by instrument, best and worst | Built 2026-11-21 |
| Scorecards | Text table on `/` | Partly: no separate page |
| Improvements | Card on `/` with Copy for Claude | Partly: no separate page |
| Decisions | Recent orders table on `/` | Not built as a page (data exists: orders, refusal reasons, log events) |
| Left menu and account switcher | none | Not built |
| Phone versions | The same page is responsive | Built (checked at 390px wide) |

## Suggested order for adding pieces
1. Decisions page `/decisions`: every order with the bot, the decision, and why it was approved or refused.
2. Scorecards page `/scorecards`: one row per strategy and market, with trade count, t-statistic and "counts as proven".
3. Improvements page `/improvements`: notes grouped by area and severity, same Copy for Claude button.
4. Left menu and account switcher once there are 3 or more pages.
5. "Your share" of prop profits view (needs your decision on how to show it).
6. Two-step login (security item, do before any live money).

## How to add one piece safely
- Add a route in `dashboard.py` next to `/account/<id>`: login check first (`guard()`), read-only queries, a template string.
- Write one test in `test_app.py` or a new `test_*.py` that logs in and checks the page text.
- Run `python3 -m unittest discover -p "test_*.py"`; all tests must pass before you upload.
- Pages that only read the ledger are low risk. Anything with a button that changes something needs the CSRF check (copy an existing POST route).


## Status
- Decisions page: BUILT (/decisions, linked from Home). Scorecards page: BUILT (/scorecards, linked from Home). Improvements page: BUILT (/improvements). Menu and account switcher: BUILT (row of links on every page plus an account dropdown). 'Your share' page: BUILT (/share). Two-step login: BUILT (needs DASH_TOTP_SECRET set). UI plan complete.
