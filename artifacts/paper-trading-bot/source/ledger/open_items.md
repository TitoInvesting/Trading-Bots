# Ledger open items (2026-11-13)

Settle these once the prop firm account is chosen. Nothing here is built yet unless it says so.

## Prop firm rules and sizing
- Account size and the firm's rules: copy from the firm's own help center into `prop_rule_sets` (daily loss, max drawdown, contract caps, consistency rules, payout rules).
- Budget cap and per-instrument contract caps: set at the firm's maximums ("trade as much as possible, inside the rules"). Placeholders until the account is known.
- Safety buffer: the bots stop opening trades at a set share (for example 80%) of the firm's daily-loss and drawdown limits, so one bad trade cannot cross the line. Number to be chosen by Tito.
- Risk percentages (3% per trade, 8% daily) were written for a small account: tighten them to match the firm's dollar limits.
- Drawdown after a payout: some firms change the limit after a payout. The drawdown check must follow the firm's definition. (Tito asked for a reminder about this.)
- During an evaluation or practice stage, profits are not payable (only the fee is real money). Once funded, the firm's profit split decides Tito's share. How to show "your share" is undecided.

## Withdrawals and payouts
- Built: payouts and withdrawals do not count as drawdown or as a loss, and reset the sizing baseline.
- Built: "earned" views exclude firm capital, deposits, withdrawals and payouts. They only feed the screens; the bots trade with the full balance.

## Backups and moving machines (see backup_ledger.py)
- Built: backup script (SQLite backup API, hash-chain check on every copy, manifest of chain heads, pruning).
- To decide: where the backup folder is copied to (a second place off the machine), how often (daily suggested), and where the newest chain head is stored separately.
- To decide: how the bots restart after a restore (start paused until the ledger matches the broker's records).

## Carried over from the spec
- Pause behavior for closing orders; database and chain-head location; how pause/resume/go-ahead are triggered; event blackout source; how prop_sim_days is computed each day; first paper platform.

## Always-on running (added 2026-11-13)
- Not built yet (there is no app yet). Plan: the bots run on the server as a background service, not inside a web page or browser tab.
- Needed: automatic restart after a crash or reboot (a service manager or Docker restart policy), a heartbeat the bots send every minute or so, and an alert to Tito's phone if the heartbeat stops.
- Needed: all scheduled work (scans, the 7-8 PM weather window, daily backups) runs on the server's own schedule, never depends on the dashboard being open.
- Needed: on every restart, bots come back paused until the ledger matches the broker's records.
- Confirmed by Tito 2026-11-13: all four above are required (auto-restart, heartbeat + phone alert, server-side schedules, restart paused). Build the runner and heartbeat first, then test by closing laptop and tab.
- Hosting: a plain Linux VPS (not Replit workspace/Autoscale, which sleep or scale to zero). Pick: Linux, 2 vCPU / 4 GB RAM, US East datacenter, daily snapshots on, SSH keys only. Candidates: Hetzner (cheapest), DigitalOcean or Vultr (easier, US locations). Check current prices before buying.
- Rule: the VPS holds nothing that exists only there. Backups (see backup_ledger.py) get copied off the VPS.

## Mac as the always-on machine (added 2026-11-13)
- Tito is leaning toward a Mac as the main machine, ASAP, instead of a VPS (VPS options compared: Vultr/DigitalOcean month-to-month; Hostinger KVM 2 cheaper on a 24-month prepaid term but renews higher; check prices on provider sites).
- MUST build: keep-awake so the bots never pause on a Mac. Needed: stop sleep (caffeinate or Energy settings: prevent sleep when display is off, wake for network access, start up after power failure), run the bots as a launchd service that starts at boot and restarts on crash, auto-login or a service that runs before login, plugged in at all times, lid-closed plan (a MacBook sleeps when closed without an external display; a Mac mini avoids this), automatic macOS updates/reboots handled so bots come back paused until reconciled.
- Also needed on a Mac: stable internet (wired if possible), a UPS or battery for power blips, heartbeat + phone alert (same as VPS plan), off-machine backups.
- Replit: possible but not preferred. Only a Reserved VM deployment stays on (not workspace, not Autoscale). Price not checked. Less control and privacy than a Mac mini (data and keys on Replit's servers). Check pricing and how files persist before choosing.

## Remote control from El Salvador (added 2026-11-13)
- Plan under consideration: Mac mini stays in the U.S., MacBook used from El Salvador to control it. Possible.
- Needed: dashboard reachable by browser; private network (Tailscale, check current terms) plus Screen Sharing/SSH for fixes; mini set to restart after power loss (test by unplugging once); UPS on mini and router; a person in the U.S. who can power-cycle it; heartbeat + phone alert; ability to unpause bots remotely after a restart; two-step login on the dashboard and broker accounts; log in to the broker once from the MacBook before traveling.
- Alternatives noted: refurbished Lenovo ThinkCentre M710 Tiny on Linux (cheap, but check Windows-only platforms like NinjaTrader), or a VPS (own power and internet, safest while away). Undecided.

## Withdrawing while abroad (added 2026-11-13)
- Concern: withdrawing from U.S. brokerage to U.S. bank while in El Salvador. Likely fine if the bank is in Tito's name and already linked, but extra verification or a short hold is possible.
- Before leaving: link and test the bank with a small transfer; set up an authenticator app plus backup codes (do not rely on a U.S. SMS number); update recovery email/phone; use the same devices.
- Ask each broker and Lucid, in writing, whether logins and withdrawals from abroad have limits or extra steps. Keep the answers.
- Plan a day or two of slack on payout dates.

## Hosting decision (updated 2026-11-13)
- Current plan: Replit Core + Reserved VM deployment (private publishing is included in Core; free Starter plan cannot create Reserved VMs). Per Replit's own assistant (Tito pasted): smallest Reserved VM 0.25 vCPU / 1 GiB at $0.0104/hour (about $7.59 per 730-hour month), applied to Core's $20 monthly credits; overage is billed. Recheck on Replit's docs before paying.
- Third-party article gave different numbers ($15 VM, $25 credits): trust Replit's own docs.
- Test before real money: ledger DB and backups survive restarts on Replit; watch memory on the smallest size and move up only if needed; keep API keys in Replit secrets; copy backup bundles outside Replit; watch AI-feature use against the same credits.
- Fallbacks: VPS, Mac mini (more privacy and control), ThinkCentre M710. App restores from one backup bundle, so moving later is easy.

## Replit configuration for futures + crypto (added 2026-11-13)
- Scope for now: futures and crypto only. Other markets expected after the move to a Mac mini.
- Reserved VM, private publishing on. Start on the smallest size, move up one only if memory/CPU stays high. One background process (bots + ledger, single writer); dashboard only reads.
- Auto-restart; bots always restart paused until ledger matches broker.
- Server clock UTC; convert to Pacific for display; bots must handle futures daily break and weekend close; crypto runs 24/7.
- TEST FIRST: ledger files survive redeploy and restart on Replit. If not, use persistent storage or an outside database.
- Daily backup bundle copied outside Replit.
- Secrets in Replit secrets only. Crypto API keys: withdrawals disabled; restrict to the VM's IP if possible (check whether the Reserved VM has a fixed IP).
- Dashboard: two-step login.
- Heartbeat every minute plus outside uptime monitor; phone alert on either failing. Watch Replit credits.
- Paper first; live go-ahead stays locked until unlocked in Controls. Lucid rules and safety buffer go into the ledger before any real futures account.

## Old app review (tito-options-investing zip, reviewed 2026-11-13)
- SECURITY: old .replit had a Gemini API key in plain text (3 files in the zip). Rotate it (delete in Google AI Studio, make a new one). Never put keys in .replit; use Secrets.
- Why it paused: scanner (every 10 min) and order reconcile ran as in-process setInterval; a self-ping "keep alive" plus an external /api/cron ping were workarounds. Cannot confirm which Replit deployment type it ran on (.replit says deploymentTarget "gce", believed to be Reserved VM; unverified).
- Old data: Postgres "documents" table was the source of truth (SQLite file also present); no persistent-disk guarantee noted. Reinforces: test ledger survival on restart first.
- Results in the zip (paper, CRYPTO_LIVE_MODE=false): 185 closed crypto trades, summed gain about -313% (avg about -1.7% per trade); options sample tiny; kill switch tripped 2026-09-25 with realized loss $6,269 against a $500 daily limit (limit checked only at order time on realized losses, so it overshot).
- Worth porting as ideas: single choke point for all orders; arm switch defaults to paper; idempotency key; order reconcile loop; LLM quota circuit breaker (throw, never return null); per-strategy stats. Do NOT port: single-file 7,800-line server, in-process loops tied to the web server, JSON/Postgres mix.
- New breaker must check unrealized loss too and halt mid-day, not only before new orders.

## Carried over from the old app (built 2026-11-13)
- Built: watchdog.py (open-loss watchdog). Counts open losses plus realized and fees against the daily-loss and drawdown limits; on a breach it pauses the account and logs it. Meant to run every minute from the bots' service. 5 new tests, 54 total passing.
- Built: a pause written by the watchdog stops new risk but still lets closing orders through (so a position is never trapped). A pause pressed by hand still blocks everything. Spec decision "pause behavior for closing orders" is still open: confirm with Tito.
- Already in the new design (no work needed): single order checkpoint (the breaker), paper default with a locked live go-ahead, duplicate-order protection, append-only history.
- Still to build later: order reconcile loop against the broker, AI quota breaker (throws, never returns nothing), per-strategy scorecards.

## Improvement notes (added 2026-11-13, Tito: "this is a must")
- Built: tables improvement_notes and improvement_note_status (append-only), view improvement_notes_current; improvement_notes.py (add_note, set_status, list_notes, open_count, export_for_claude); 6 new tests, 60 total passing. The whole-database backup already includes the tables.
- Built: "Copy for Claude" text is self-contained (note, evidence log events and orders, recent log lines, rules for Claude), secrets are scrubbed on write and on export, and exporting marks the note "sent to Claude".
- Rule: notes never change code, limits or accounts. Tito reads them and brings them to Claude, who waits for his go-ahead.
- Mockup: Improvements page (desktop), menu entry with count on every desktop page, Home card on desktop paper and live and on mobile Home. Not done: the mobile Improvements page.
- To build with the bots: who writes notes (Meta/Audit bot, data health monitor, cost tracker, risk watchdog, override scorecard, the user), when a note is urgent (phone alert), weekly report section for open notes, a "Copy for Claude" button wired to export_for_claude, mark done / dismiss buttons.
- Also include in every export an app version line and the data-folder path once those exist.

## Who writes improvement notes (decided 2026-11-13)
- First writer: the Meta/Audit bot (Tito: "the audit bot seems like the best candidate"). It watches system-wide results and writes notes for repeated mistakes, strategies that keep losing, calibration problems, and suggested rule changes.
- Keep for later (not decided, add one at a time as each bot exists): data health monitor (stale prices, missing candles, broken feeds), cost tracker (API spend above plan), risk watchdog (limits approaching; watchdog.py already pauses accounts), override scorecard (manual overrides that hurt), a "Write a note" button for Tito himself.
- Urgent should mean the app may be unsafe or blind (bot stopped, dead price feed, ledger and broker disagree, limit crossed) and should buzz the phone. Attention = strategy problems. Info = cost and tidy-ups.
- Guard against noise: cap notes per day per source and skip duplicates of an open note; tune during paper trading.

## Multiple prop firm accounts (asked 2026-11-14)
- How it works today: every prop account is its own ledger account (own row, own limits, own instrument caps). Adding one is a new account row plus a limits row; there is NO "Add account" button or helper yet (to build: Controls card with firm, account size, rule set, platform; the account stays locked until its limits are set).
- How firm rules are enforced: today the live breaker checks the limits table (budget cap, percent limits, contract caps). The firm's own dollar rules (prop_rule_sets) are only used in the paper prop simulation. To build: translate each firm rule into the account's limits at a safety buffer (for example 80%), copy from the firm's help center, and show the rules next to the account.
- Gaps to build: cross-account checks (no opposing positions across accounts at the same firm, since Lucid bans hedging across accounts; one total exposure cap across all prop accounts; account-count limits per firm, Lucid up to 10 evaluation+funded and 5 funded); consistency rule check; firm-specific rules per account.
- Rules change: the rule-change watcher (future agent) should compare each firm's help center to the saved rules and write an improvement note when something changes. Until it exists, Tito rechecks rules monthly and after every payout.
- The firm is the final judge. The app only knows the rules we copy into it, and a mistake there can still cost an account. Always read the firm's rules for every new account before unlocking it.

## Built 2026-11-14: prop accounts and shareable copy
- Built: prop_accounts.py (set_firm_rules, add_prop_account, set_stage). Limits come from the firm's dollar rules at a safety buffer (default 80%); the account trades with the whole firm capital; firm capital is a deposit, never earned; a new live account stays locked until Tito's go-ahead. Refused if the firm's rules were last read over 30 days ago, if the firm's account-count caps would be exceeded, or if any contract cap is missing.
- Built: breaker check 9 (prop_cross_account): no opposite position in the same market on another account at the same firm (unless the firm allows hedging), and one margin cap across the firm's accounts. Exits are never blocked. instrument_groups lets MNQ and NQ count as the same market (fill it in).
- Built: share_copy.py. A shareable copy has code + learning snapshot (scorecard numbers and finished lessons, money amounts and account names removed), optional anonymized thoughts, optional read-only history archive. Never the live ledger, accounts, limits, withdrawals, settings or keys. verify_share_copy checks it. load_learning puts it into a new owner's fresh ledger as advice (inherited_learning/inherited_lessons) that can never count toward their go-live review.
- Tests: 79 passing (cross-account and share-copy tests were checked by breaking the code and seeing them fail).
- Mockup: Controls (desktop and mobile) now have "Prop firm rules", "Add a prop firm account" and "Share a copy of the app" cards.
- Known gaps: the hedge and margin checks see filled positions only (an approved order not yet filled is not seen); the drawdown percent is against the account's high-water balance while a firm's trailing drawdown is a fixed dollar distance (the buffer absorbs it while profits are small); the buttons are not wired to a real app; Lucid's numbers in the mockup are sample data; instrument_groups must be filled for each market (MNQ/NQ, MES/ES, MCL/CL, MGC/GC).
- Still to decide: whether a shared copy should also reset the bots' own scorecards (it does: new owner's scorecards start empty); how the new owner learns what is "advice" versus their own results on the dashboard; a license/terms note for the person receiving a copy.

## Share copy defaults (2026-11-14, Tito: "add the optional stuff")
- Lessons, anonymized thoughts and the read-only history archive are now ON by default in make_share_copy and ticked in the Controls card (desktop and mobile). Each can be switched off.
- Caution recorded: the history archive is the full ledger with real account names and amounts (only the lessons and thoughts are anonymized). Untick it for anyone who should not see the history. It is never loaded into the new owner's ledger.

## Model choice (2026-11-14)
- Tito's choice: Sonnet for most work, Haiku for small jobs; no Opus/Fable by default (revisit only if paper scorecards show a stronger model earns its cost). Keep the model a swappable setting, and log which model made every decision.
- Multi-model platforms (Jenova AI looked at): not used for now. Reasons: undisclosed routing hides which model decided (breaks scorecard attribution), an extra vendor between the bots and the market, unclear unattended/scheduled use, tiered usage pricing. Revisit if it offers a documented API with per-call model logs, clear data terms and uptime history. To test a second opinion, call another vendor's model directly during paper trading.
- Jenova API docs read 2026-11-14 (jenova.ai/en/platform/docs): real REST API, model can be pinned per request and each reply reports its model, cost returned per call ($0.01 per session, $0.50 hold per request, no per-token list), API data not used for training, US storage. Blockers: no scheduled/background runs ("coming soon"), no uptime/status page or SLA, rate limits only in the dashboard, routing unexplained when no model is pinned, no SDKs/webhooks. Decision unchanged: not used for now. Reopen if scheduling, published limits and an uptime record appear.

## Perplexity (looked at 2026-11-14)
- Different kind of tool from Jenova: search-grounded answers with citations. A candidate SOURCE for the News Agent (which has had no good source), not a replacement for the model that decides trades.
- Prices (Perplexity docs, Nov 2026): Search API $5 per 1,000 requests ($1 with fast search); Agent API tools: web_search $2.50 per 1,000 ($1 fast), fetch_url $0.0005, finance_search and people_search $5 per 1,000. Sonar token and request rates are from a third party dated June 19, 2026 (Sonar $1/$1 per million tokens + $5 per 1,000 requests); recheck.
- Rules if used: log every answer with its cited links in the ledger; treat everything it returns as untrusted data, never instructions; cross-check anything that would move a trade against the original source; never use it for live prices (those come from the broker feed); watch cost per call.
- Test during paper trading, scored like any signal. Not decided.

## Alternatives to Claude as the brain (asked 2026-11-14)
- Tito's question: Jenova and Perplexity as ALTERNATIVES to Claude. Notes: Jenova has no model of its own (routes to OpenAI, Anthropic, Google, xAI and others), so it is a middleman to the same models; Perplexity is search-first and likely a weaker fit as the decision brain (unverified). Real alternatives to compare are other vendors' models called directly (OpenAI, Google, xAI, DeepSeek).
- Plan: bake-off during paper trading. Keep the model a swappable setting, log the model and cost of every decision, run Claude and one other model on the same decisions, and let the scorecards decide. Criteria: exact instruction-following, clean structured output, tool use, cost per decision, uptime, rate limits, data terms.
- Caveat: no trustworthy outside comparison found; do not rely on vendor benchmarks.

## Lucid Trading rules read (2026-11-14, from support.lucidtrading.com Rules and Guidelines)
- Bots and trade copiers allowed; Tito fully responsible for software errors.
- HFT prohibited, no numeric limit given, automated detection; warning then profit removal + permanent ban. -> add order-rate cap + minimum hold time in code.
- Microscalping: flagged if >50% of profits come from trades held 5 seconds or less. -> minimum hold time above 5s; add scorecard check.
- Hedging prohibited ACROSS accounts, including other users/firms, mini vs micro of same contract, and correlated assets (e.g. long ES in one account, short NQ in another). Allowed inside ONE account. Penalty: reset to prior day balance, repeat = breach + ban. -> instrument_groups must include correlated groups (equity index, metals, energies), and the check must also cover accounts at other firms.
- Close all positions by 4:45 PM ET Mon-Fri (auto-closed); resume 6:00 PM ET Sun-Thu; holidays: close before market close. LucidLive: no swing; Tradovate 4:45, Rithmic 4:15 PM ET. -> bots flatten before the cutoff.
- Inactivity: need at least $1 net P/L in any 30 calendar days or account is deleted.
- News: red-folder news trading is a hard breach on LucidDaily; allowed on Flex/Pro/Direct. -> event blackout depends on account type.
- Martingaling strongly discouraged. Scaling in (DCA) allowed. Scalping allowed if realistic.
- Restricted countries: US and El Salvador NOT listed; logging in while traveling not addressed -> ask Lucid support.
- NOT in this collection: drawdown/loss/profit-target numbers per account type (look in other Lucid help sections). Still need: which Lucid account type.

## Lucid account choice: 25K Daily Funded (Tito, 2026-11-14)
- From Lucid's rules card: max loss limit $1,000; daily loss limit (DLL) $600; drawdown type Intraday; no consistency rule; max size 2 minis OR 20 micros; activation fee free; daily payouts.
- Ledger settings (80% buffer): loss limit $800, daily limit $480. Contract cap in mini-equivalents (micro = 0.1, 2.0 max).
- Daily = red-folder news trading is a HARD BREACH -> event_blackout (check 5) must become real for this account; pick a calendar source.
- Intraday drawdown trails the day's peak including open profit -> track intraday high-water with open P&L (known gap now required).
- Still to confirm: does the 25K Daily have an evaluation stage with different numbers; does the drawdown stop trailing at a level; what the daily limit does when hit (pause vs breach).

## LucidDaily rules read in full (2026-11-14, LucidDaily collection) - Tito's pick: 50K Daily
- 50K: max loss limit (MLL) $2,000; daily loss limit (DLL) $1,200 (soft: no more trades until next session; DLL is optional at checkout ON/OFF); intraday drawdown on funded; max 4 minis or 40 micros; profit split 90/10; no consistency on funded (eval has 50%); eval profit target $3,000 (25K: 1,250; 100K: 6,000; 150K: 9,000); one-time eval fee, price not in article.
- MLL trails real-time P&L (open profit likely counts, page not explicit). Locks once balance exceeds the Initial Trail Balance: 50K = $52,100 trail, locked MLL level $50,100 (start + $100). Breach = balance reaches MLL (hard).
- DLL stays fixed; if MLL trails above DLL, MLL is the binding limit. Page silent on DLL reset time and whether open P&L counts.
- News: USD red-folder = hard breach on Daily; must be FLAT from 1 minute before to 1 minute after the event (no holding or opening).
- Payouts: need profit above buffer (50K: $52,100) and positive net profit since last payout; $500 minimum; up to profit above buffer; requests final once submitted; paid within 2 business days. Page silent on drawdown after payout (still to ask Lucid).
- Maximum Daily Profit (6K/8K/10K/12K for 25K..150K per article text) automatically moves you to live account; check what this means before relying on big days.
- Ledger settings (80% buffer, 50K): loss limit $1,600, daily $960, cap 4 minis-equivalent (micro = 0.1). Add buffer-aware payout check.
- Questions for Lucid support: DLL reset time and open-P&L treatment; drawdown after payout; login from abroad; what "Maximum Daily Profit moves you live" does to a funded Daily account.

## Built 2026-11-14: Lucid-only checks (futures with Lucid ONLY, per Tito; nothing applies to other firms or markets)
- lucid_rules.py + schema tables lucid_rules, equity_marks, news_events, news_calendar_loads, correlation_groups. add_lucid_account(...) creates a LucidDaily account with Lucid's own numbers (25K/50K/100K/150K), 80% buffer, locked until go-ahead.
- Intraday trailing max loss: line = highest equity seen (open profit included) minus MLL, locks at start+$100; bots quit at line + 20% cushion. Watchdog check_lucid samples equity, returns flatten_now, pauses (manual resume) at the cushion.
- Daily loss limit: session day from 6 PM ET (assumption), open losses counted (assumption), resets itself; optional per account.
- News: no new risk 10 min before to 3 min after a USD red-folder event; flat window 3 min before to 3 min after (Lucid needs 1/1); calendar missing or older than 24 h = new risk refused. Exits never blocked.
- Breaker refuses new risk if the watchdog has not sampled equity in the last 120 s (also proves the watchdog is alive).
- Hedging: Lucid correlation groups = whole categories (equity index, metals, energies) across all Lucid accounts; micro = full size; single-account hedging allowed.
- 99 tests pass; mutation checks confirmed (lock, hedge, news, fresh-mark each fail the tests when broken).
- STILL OPEN: news calendar source (load_news_events needs a feed; manual entry works); sampling every few seconds while in a trade (a spike between samples is missed); combined size cap across instruments (4 minis / 40 micros total) not enforced; flatten by 4:45 PM ET and session times not built; positions in accounts outside this ledger (other firms or people) cannot be seen by the hedge check; unfilled approved orders ignored by hedge check; Lucid correlation list is category-level (ask Lucid for the exact list); DLL reset time and open-P&L treatment, drawdown after payout, login from abroad: ask Lucid support.

## Built 2026-11-14 (second pass): close, size cap, news feed (Lucid only)
- Hours: lucid_rules.hours_state. Closed 4:45 PM ET to 6 PM ET (Mon-Thu), Fri 4:45 PM to Sun 6 PM ET; no new risk the last 30 min; watchdog says flatten (reason session_close) the last 15 min and when closed. close_et per account (LucidLive: Tradovate 16:45, Rithmic 16:15). Holidays/early closes: market_closures table via load_closures (typed by hand; NOT filled yet, so holidays are unknown until you add them).
- Size: minis and micros counted together (micro = 0.1); 50K cap 4 minis. Unknown instruments count as full minis.
- News feed: news_feed.refresh_calendar (Forex Factory weekly JSON via faireconomy mirror; unofficial; field names unverified live because the sandbox cannot reach it). Run every few hours; failure logs an error and the breaker's 24h staleness rule refuses new risk. Coverage ends at the end of the fetched week(s).
- Open: verify the feed live on the real host and compare CPI/jobs/FOMC with BLS and Fed calendars; fill market_closures from the exchange holiday calendar; decide an alert when the feed fails; sampling every few seconds in a trade; accounts outside the ledger; unfilled approved orders ignored by the hedge and size checks.
- 109 tests pass; mutations (weight, closed, DST, feed coverage) each fail the tests.

## Built 2026-11-14/15 (third pass): holiday guesses and alerts
- market_closures seeded (INSERT OR IGNORE, hand entries win) with conservative GUESSES: Nov 26 closed, Nov 27 close 1 PM ET, Dec 24 1 PM ET, Dec 25 closed, Dec 31 1 PM ET, Jan 1 2027 closed. CME's own page did not give equity index times; a third-party summary (crosstrade) said Thanksgiving closed, Black Friday ~noon CT, Christmas closed. VERIFY on CME's holiday calendar; 2027 list missing.
- alerts table + alerts.raise_alert (deduped per key for 6 h, secrets scrubbed, pluggable notify); news feed failure raises one urgent alert. Phone delivery and a dashboard card for open alerts are not built (mockup not updated).
- Market hours (CME equity index futures, third-party sources, verify): Globex Sunday 5 PM CT (6 PM ET) to Friday 4 PM CT (5 PM ET), daily break 4-5 PM CT (5-6 PM ET). Lucid closes positions at 4:45 PM ET, so the bots never trade the last 15 min before the exchange break.
- Gemini/YouTube research idea (Tito, 2026-11-14): Gemini reads YouTube transcripts so trader videos could be summarized into notes; also audiobooks of the plan's books. Caveats: audiobook uploads on YouTube are usually unlicensed (plan already excludes raw book text for copyright); notes from traders are untrusted hypotheses, scored on paper; Gemini would be a research helper only, outside the trading pipeline, human-reviewed; transcript access should use YouTube's own caption data, not scraping.
- Chris James Cooks: checked 2026-11-15. Website and About page are template-built with placeholders, no named strategies, no track record, no prices, unsourced claims (9K clients, 100+ awards); YouTube channel is a crypto channel with no verifiable record. Not a source for the bots. A comment recommending him can be a scam pattern (advisor invites to WhatsApp/Telegram); do not contact.

## Research notes pipeline (Tito, 2026-11-14): Gemini fetches YouTube transcripts, Claude writes the notes
- Tito's call: fine to use book audiobooks found on YouTube (private use, never shared). Keep it that way: book-derived notes are concept notes in his own words, no long quotes, and stay OUT of the shareable copy by default.
- Flow: Tito picks reputable channels/videos/books -> Gemini returns the transcript -> Claude writes a short concept note (idea, when it applies, what would prove it wrong, source link) -> note goes in a research-notes area, status "untested hypothesis" -> only the paper-trading scorecards can promote an idea; notes never change code or limits.
- Test first with ONE video: confirm Gemini really returns the full transcript (not a summary), check caption errors (numbers, tickers, terms), and note length/cost. Long audiobooks are 10+ hours: process by chapter.
- Caveats: auto-captions garble numbers; audio has no charts; Gemini stays a research helper outside the trading pipeline; trading code stays all Claude.

## Reputable people to learn from (researched 2026-11-14; names confirmed by search, background partly from general knowledge, so verify)
- Rob Carver: ex-systematic hedge fund trader (AHL), author of Systematic Trading and Leveraged Trading, open-source pysystemtrade, blog; many Top Traders Unplugged interviews (position sizing, diversification, why most trend-following improvements fail). Best fit for the risk-sizing curriculum item.
- Andreas Clenow (Acies Asset Management): Following the Trend, Stocks on the Move; clear, explainable trend models; interviews on Top Traders Unplugged and others.
- Ernest Chan: Quantitative Trading, Algorithmic Trading; blog; ML for traders. Backtesting and mean reversion.
- Marcos Lopez de Prado: Advances in Financial Machine Learning; free papers on SSRN (deflated Sharpe, backtest overfitting). Matches the statistics rule.
- Podcasts with professionals: Top Traders Unplugged (Niels Kaastrup-Larsen; managed futures managers), Flirting with Models (Corey Hoffstein; portfolio construction).
- Lower tier (hypotheses only): prop-firm and ICT-style YouTubers; self-reported income, often sell mentorship (e.g. JJ Simon, already noted).
- Caveat: most of the above is slower, multi-day trend/portfolio work, not intraday trading under Lucid Daily's rules; they teach risk, validation and design more than ready-made intraday strategies.
- Transcripts: Tito downloads them as txt (podcast pages, YouTube captions); Claude writes concept notes per the research notes pipeline.

## Book list for transcripts (2026-11-14; titles mapped from author names in the plan, verify)
- Audio-friendly first: Douglas Trading in the Zone; Schwager Market Wizards series; Dalio Principles and Big Debt Crises; Soros The Alchemy of Finance; Chan Quantitative Trading (money management chapters); Lewis Flash Boys (outdated, low priority).
- Needs figures/formulas (audio loses content; use free papers or lectures instead): Hull; Natenberg; Vince; Neftci; Joshi; Lopez de Prado AFML; Jansen; Chan Algorithmic Trading; Murphy; Nison.
- Free substitutes: Thorp Kelly papers; Lopez de Prado SSRN papers (deflated Sharpe, backtest overfitting); CME Group Institute free courses.
- Author only, title unknown (ask Tito or find in the plan doc): Sterling, Ravenshaw, Hale, Chen & Tsang, Hand, Christian, Crack, Grover.
- Also in plan: Keynes, Adam Smith, Harris Trading and Exchanges.

## Research notes started (2026-11-15)
- research_notes/douglas_trading_in_the_zone.md: first concept note (Trading in the Zone, from Tito's transcript). Chapters 1, 2, 7 (core) and 11 read; 3-6 and 8-10 only searched. Not part of the shareable copy. Untested ideas only: skip-log, 20-trade block review, scale-out A/B, decay alarm, override scorecard.

## Research notes are for the bots too (Tito, 2026-11-15)
- Built knowledge.py: notes in research_notes/ have a header (id, status, agents, topics) and a short "## For the bots" section; agents call notes_for_prompt(conn, dir, agent, topics=...) and get only that section, inside a guard line that says it is data, not instructions, never overriding limits, the breaker or strategy rules. Size cap per call. Each use is logged (note_uses: note, text hash, agent, account, decision) so scorecards can compare decisions that used a note against those that did not. Only Tito can set a note's status (untested / supported / rejected); rejected notes are never shown; a note cannot promote itself.
- Still to build: the agents themselves must call it and cite note ids in their reasoning; a scorecard slice "decisions citing a note vs not"; a dashboard view of notes and their status with a Tito button to set status; a rule that notes are re-read when a file's hash changes.
- Second note: research_notes/dalio_big_debt_crises.md (A Template for Understanding Big Debt Crises, Part 1; slow macro context for the Regime/News agents, not intraday signals; figures need checking against the book). "Principles" still needed as its own transcript.
- 120 tests pass; mutation checks (human-only text leaking, non-Tito status, rejected notes shown) each fail the tests.

## Market Wizards note (2026-11-15)
- research_notes/schwager_market_wizards.md written from the Marcus interview only (id schwager-wizards-marcus, untested). Need transcripts for the other interviews.
- research_notes/soros_alchemy_of_finance.md written (id soros-alchemy, untested) from the theory chapters; real-time experiment portion not fully seen.

## Quant resources link (saved 2026-11-15)
- https://github.com/LucindaYa/quant-resources (PDF library, no code). Wanted: Advances in Financial ML, Probability of Backtest Overfitting, Statistically Sound ML for Algo Trading, Systematic Trading (Carver), Kaufman Trading Systems and Methods, Building Automated Trading Systems. Skip HFT/microstructure (Lucid bans HFT).
- Tito supplied Chan, Quantitative Trading (txt) 2026-11-15.
- research_notes/chan_quantitative_trading.md written (id chan-quant-trading, untested); only ch. 6 and part of ch. 3 read closely.
- Repo books not yet received from Tito; WebFetch can't download PDFs, so he must supply them.
- research_notes/bailey_probability_of_backtest_overfitting.md written (id bailey-pbo, untested) from a summary of the public paper. Advances in Financial ML book not available; needs a file from Tito.
- Idea for later: PBO/CSCV check in the scorecard once several variants per strategy exist.

## Prop firm research (2026-11-15)
- Phase 1 = multiple Lucid accounts (futures). Crypto and forex deferred (maybe Phase 2); second firm only after first account passes and pays out.
- Crypto prop candidates (unverified, ask in writing): HyroTrader (perps, simulated; ask US eligibility, drawdown type, bot rule), Apex/Bulenox (CME micro BTC/ETH). Lucid reportedly lists no crypto futures (ask Lucid).
- Forex: FTMO US route (OANDA, MT5) and The5ers (cTrader) reportedly accept US; check later. MyFundedFutures: Fair Play policy reportedly allows own-settings automation; read official articles. Funded Futures Family bans bots. Topstep reportedly bans VPS.
- Lucid hedging ban covers other firms and correlated markets: widen the hedge check across firms before a second firm is added.
- research_notes/chan_algorithmic_trading.md written (id chan-algo-trading, untested); chapter bodies 2-7 not read, only key points. Source: PDF supplied 2026-11-15.
- research_notes/carver_systematic_trading.md written (id carver-systematic, untested): framework summaries read, theory/practice parts not. Candidate to feed the sizing design (volatility target, forecast scaling, position inertia) once strategies exist.
- research_notes/lopezdeprado_advances_in_financial_ml.md written (id lopezdeprado-afml, untested); partial read. Ideas for later: record every backtest (variant counter), deflated Sharpe, purged/embargoed validation, triple-barrier labels, meta-labeling. Related note: bailey-pbo.
- research_notes/aronson_masters_statistically_sound_ml.md written (id aronson-tssb, untested): intro and significance-test sections only; rest is TSSB manual. Note: the earlier title list credited this book to Masters alone; authors are Aronson and Masters.
- research_notes/vanvliet_building_automated_trading_systems.md written (id vanvliet-bats, untested): design chapters only; rest is C++/.NET code. Ideas: logic map and data-mapping docs before coding, stage-gate review, shutdown criteria per strategy.
- Repo CORRECTION: "Perry Kaufman - Trading Systems and Methods (5th ed) (2013).pdf" IS in the repo. Other repo titles worth trying: Michael Moore Successful Algorithmic Trading; Rishi Narang Inside the Black Box; Professional Automated Trading; Quality Money Management; Colby Encyclopedia of Technical Market Indicators; Python for Finance. Skip HFT/microstructure/Chinese-language items.
- research_notes/kaufman_trading_systems_and_methods.md written (id kaufman-tsm, untested): testing (ch21) and risk (ch23) slices only; strategy chapters 8-20 unread (huge). Offer: pick chapters (trend systems, spreads, seasonality, day trading) for a second pass.
- research_notes/halls_moore_successful_algorithmic_trading.md written (id hallsmoore-sat, untested): chapters 2, 3, 5 (opening) and 13 read; chapters 6-16 not read. Ideas: hypothesis/null-hypothesis template for each strategy, parameter-sensitivity surface check, five-family risk log, cost model with slippage.
- research_notes/narang_inside_the_black_box.md written (id narang-black-box, untested): research, model-risk/monitoring, cost-model types read; portfolio construction, execution, data, evaluating-a-quant not read. Ideas: stale-signal rule (no forecast means hold/flat, never keep trading), live-vs-expected monitors (hit rate, slippage, loser hold time), exposure-overlap log, scheduled re-test of each strategy.
- research_notes/durenard_professional_automated_trading.md written (id durenard-pat, untested): chapters 9-13 (opening), 21, 24-27 read; chapters 1-8, 14-20, 22-23, 28 not read. Ideas: swarm (paper scorecards decide who trades), regime read from strategy performance, per-bot and per-account views with net orders, reconciliation on restart, error ledger, stale-quote filters, scheduler that blocks entries before news/weekend, risk layer that cuts losers first. Offer: second pass on fitness feedback (ch12) and execution costs (ch16).
- research_notes/kumiega_vanvliet_quality_money_management.md written (id kumiega-qmm, untested): process chapters read (stages and gates, regression suite, probation, SPC, failure analysis); chapters 4-5, 7-11, 13-16, 18-22, 24-27, 30 not read. Ideas: stage/gate field per bot in the ledger, written acceptance criteria before backtest, gold-standard regression test per bot, SPC control limits from backtest, root-cause entry for every breaker trip, monthly promote/hold/retire review.
- research_notes/colby_encyclopedia_technical_market_indicators.md written (id colby-encyclopedia, untested): methods chapters and a handful of entries only; ~150 indicator entries unread. Ideas: nine-step walk-forward as standard backtest recipe, six-error checklist for any new indicator, equal 1/0 weights for combined indicators, ATR for stops/size, Donchian breakout baseline. Offer: second pass on Bollinger, MACD, Keltner, DMI/ADX, CCI, Market Profile.
- Colby second pass done: Bollinger, DMI/ADX, Keltner+EMA filter, MACD, Market Profile added to colby-encyclopedia. Ideas: ADX as regime filter, short-term fade inside long-term trend filter (Keltner), Bollinger as context not signal. CCI, Chande, KST, Coppock, Aroon and the rest still unread.
- research_notes/hilpisch_python_for_finance.md written (id hilpisch-pff, untested): ch.3 trend backtest, ch.6 returns/volatility, ch.10 VaR, ch.11 portfolio opening read; rest is Python tutorial/option code. Ideas: shift-by-one-day look-ahead guard as a unit test, rolling volatility estimator, log seeds for simulations, PCA check on how many independent bets the bots hold. Repo title list now fully covered except partial second passes.

## App slice 1 built (2026-11-16): runner, paper broker, trend bot, dashboard
- Files: instruments.py, market_data.py, paper_broker.py, bots.py, runner.py, dashboard.py, setup_paper.py, service.py, test_app.py. 135 tests pass (120 ledger + 15 app).
- Run: `python3 service.py init` (db + placeholder paper account), `demo` (SYNTHETIC bars, clearly labeled), `runner` (needs BARS_CSV), `dashboard` (needs DASH_TOKEN and DASH_SECRET env vars), `check` (heartbeat; exit code 1 if stale).
- Built: runner always starts paused; heartbeat file every cycle; check_heartbeat raises an urgent alert; every proposal goes through the circuit breaker; stops and the open-loss watchdog run every bar; order ids built from bar time so a restart cannot double-fill; bots log which research notes they were shown (note_uses); a bot that sizes to zero contracts logs a no_trade event.
- Breaker change: a pause written by 'runner' (restart) is treated like the watchdog's: it stops new risk but never traps an exit. A pause pressed by hand still blocks everything (spec decision still open).
- Dashboard: login token + signed session + CSRF; pause/resume (system or account); note verdicts (set_by tito); no live go-ahead button on purpose.
- NOT built: live data feed (LiveFeed stub), real broker connection, phone delivery of alerts, dashboard two-step login, account auto-resume next day after a daily-loss pause, Lucid rule set creation (needs Lucid's rules copied from their help center), reconciliation against a real broker, an LLM-based agent (the trend bot is rule-based; it only logs note ids).
- Placeholders to replace: margin and fee per contract (instruments.py), slippage (1 tick), paper account limits (0.5% per trade, 2% daily, 4% drawdown).
- Next: choose the data source and the paper platform (Lucid account type decides this), then implement LiveFeed; copy Lucid's rules into the ledger; test ledger survival on Replit restart; deploy runner + dashboard.
- research_notes/sec_filings_reference.md written (id sec-filings-reference, untested): filing types, timing, and a gap-tolerant learning design for a later filings agent (stocks phase). Deadlines not checked on sec.gov.

## Item 1 of the build list done (2026-11-16): scorecard and stats engine
- scorecards.py: closed round trips from fills (P&L includes fees; attributed to the bot that opened the trade), per strategy and per market, never blended. Stats: win rate, average win/loss, payoff, profit factor, expectancy, max drawdown, per-trade Sharpe and t-stat (no annualizing), required t that grows with variants tried (Bonferroni, two-sided 5%), minimum 30 trades, bootstrap risk of ruin with the seed stored. counts_as_proven is a statistics test only, NOT a go-live decision.
- Wired: runner snapshots scorecards once a day (appended rows); the dashboard shows plain-language scorecard lines. test_scorecards.py: 9 tests; 144 total pass.
- Not done: scorecards by market condition (needs the regime classifier), calibration scores for predictions, weekly report text (uses report_lines), variant registration when new parameter sets are tried (use scorecards.ensure_strategy with parent_name and variant_label every time a variant is tested).

## Skipped or left undone: bring these up again (Tito asked, 2026-11-16)
- Paper platform and data source (undecided; Tito to decide) and loading the Lucid 50K Daily rules into the ledger (needs the rules pasted from Lucid's help center).
- Rotate the exposed Gemini key (Tito's action; still in the old zip).
- Replit restart/redeploy test of the ledger (needs the Core plan; write the script and steps).
- Real historical micro futures bars for backtests (Tito exports from a free source, for example NinjaTrader sim data).
- Scorecards by market condition (needs the regime classifier); calibration scores for predictions; every new parameter variant must register itself in the variant counter (scorecards.ensure_strategy).
- Dashboard two-step login; phone delivery of alerts (pick Pushover or ntfy); account auto-resume after a daily-loss pause; decision on whether a hand-pressed pause should still allow exits.
- Unread parts of books: Kaufman strategy chapters, Narang portfolio/execution/data/evaluating chapters, Colby remaining entries, Durenard fitness and execution-cost chapters, rest of Market Wizards, Dalio Principles, Sterling/Ravenshaw/Hale/Chen & Tsang/Hand/Christian/Crack/Grover (titles unknown); "people" research via transcripts.
- Margin, fees and slippage in the paper broker are placeholders; paper limits (0.5%/2%/4%) are placeholders.

## Item 2 of the build list done (2026-11-16): backtest harness (backtest.py)
- Same code path as paper trading (runner, breaker, paper broker, ledger) in a throw-away in-memory ledger. Orders signalled on bar t fill at the OPEN of bar t+1 plus slippage (fill_at="next_open"); costs from instruments.py/paper_broker.py (placeholders); bots only see bars up to now (tested).
- walk_forward: anchored folds, parameters chosen on earlier data only, only unseen segments reported, every parameter set counted as a variant (raises the t-stat needed).
- placebo_walk_forward: shuffles the data and reruns the whole procedure (tuning included). The simpler placebo_test is biased when parameters were tuned on the same data (it looked "significant" on random data), so use it only for parameters fixed beforehand.
- Run: `python3 service.py backtest-demo` (synthetic, labeled) or `python3 service.py backtest bars.csv` (csv: instrument,ts,o,h,l,c). A full run takes minutes (the placebo repeats the walk-forward 10 times).
- Runner got two optional settings (fill_at, trade_from); paper_broker.fill_price reads the slippage setting at call time. 153 tests pass.
- Still needed: real historical bars (Tito exports); results from synthetic bars mean nothing about markets; the ignore_loss_limits default measures the raw strategy, so also run with the prop limits on before any account decision; session/rollover handling for continuous futures data is not built (continuous contract gaps will look like price jumps).

## Item 3 of the build list done (2026-11-16): dashboard Controls card
- Backups: "Save a copy now" runs backup_everything (database with chain check, code, research notes; secrets never saved); shows last copy time, files and chain head; logs a config_change event; no restore button on purpose. Copies stay on the same machine: copy the backup folder off it (still to decide where), and keep the newest chain head separately.
- Improvement notes: list of open notes; "Copy for Claude" (marks sent, secrets scrubbed, CSRF-protected POST); Done / Dismiss; "Write a note" form (source: user). The bots still do not write notes: that is item 4 (meta/audit agent).
- Not built: scheduled automatic backups (daily suggested), backup alert if none in 24 hours, off-machine copy, restore test reminder (monthly).

## Item 4 done (2026-11-17): audit agent (audit.py)
- Plain rules, no model. Writes improvement notes (source "audit"), never changes code, limits or orders. Run: `python3 service.py audit` (env BACKUP_DIR). Dedupes against open/sent notes.
- Checks: bot mostly refused by breaker; repeated errors (24h); sized to zero most of the time; placeholder margin/fees still in use; strategy losing with t < -1.96 and 30+ trades; no backup in 24h; prop accounts with no Lucid rules loaded.
- Not built: scheduling it (runner calls it daily, or host cron); a model-written audit (needs item 5's API key and cap); audit of slippage vs real fills (needs real fills).

## Item 5 done (2026-11-17): LLM review agent (llm_agent.py)
- The rule bot still originates every entry, stop and size. The model can only take, shrink or skip an entry; never create, enlarge, move a stop or block an exit. Any failure (no key, cap hit, bad answer, network) = skip the entry. The breaker still checks everything after.
- Turn on with env LLM_REVIEW=1 + ANTHROPIC_API_KEY (host secrets). Model via LLM_MODEL (default claude-haiku-5-5, placeholder choice). DATA_ROOT saves every prompt/answer to thoughts/.
- DEFAULT CAPS ARE PLACEHOLDERS (Tito: adjust later, talk more): 5 cents per decision, 200 cents per day, 300 output tokens. Token prices in llm_agent.DEFAULTS are placeholders: check current pricing.
- Not done: never run against the real API (tests use a fake client); no cache so a restart re-asks for the same bar; model never sees news/calendar; reviewer must beat the plain bot on scorecards over 30+ trades before it counts (run both as separate strategies to compare; not yet wired).

## Item 6 done (2026-11-17): phone alerts via ntfy (notify_ntfy.py)
- Runner and heartbeat check now push alerts when NTFY_TOPIC is set (urgent=priority 5). Watchdog pauses now raise an urgent alert (before, they only paused silently). `python3 service.py ntfy-test` sends a test.
- Public ntfy.sh topic = anyone with the name can read/send. Use a long random topic, keep it in secrets; NTFY_TOKEN/NTFY_SERVER for a protected or self-hosted server.
- Tito still has to: install the ntfy app, pick the topic, set NTFY_TOPIC on the host, run ntfy-test.
- Weak spot: the test that a watchdog pause sends an alert only checks the code exists; no end-to-end test with a real loss yet. Audit notes (item 4) do not push to the phone.
- Not done: iPhone Do Not Disturb behavior untested; no "daily all quiet" message (so silence could mean broken: heartbeat alert covers the runner dying, not ntfy itself failing).

## Item 7 done (2026-11-17): Master Plan and Ledger Spec updated as SUGGESTIONS (not yet accepted)
- Ledger Spec: 15 cards (test counts, new tables, breaker checks 9-11 and event blackout, exits skip 6-9, open decisions, new "Built on top of the ledger" section, 3 new open tasks).
- Master Plan: 8 cards (Phase 1 = Lucid 50K Daily, crypto/forex deferred, build-order statuses, "Built so far", "Left undone").
- Tito accepts or rejects each on its card. Unverified wording to check when reviewing: "event blackout calendar source still open" (check 4 built for Lucid only).

## Item 8 (2026-11-17): people research, blocked on real transcripts
- Podcast pages for Carver (Algorithmic Advantage #033) and Clenow (Better System Trader #013) are show notes only, not transcripts. No notes written from them.
- Need: transcripts from Tito (Gemini/YouTube route) or the books. Carver already has a book note. Clenow has no note yet (books: Following the Trend, Stocks on the Move).
- Unverified third-party claim worth checking in Carver's own words: ~4+ contracts per instrument and ~$100K+ minimum for his diversified futures approach; a 50K Lucid account likely cannot copy it (few instruments, micros).
- thenew.money (checked 2026-11-17): news/newsletter site, no named owner, no stated revenue model, "Partner With Us" page; no trading claims. Candidate News Agent source only as untrusted, scored data.
- thenew.money follow-up (2026-11-17): no Reddit or social-media discussion found (search tools reach Reddit poorly). Own editorial standards page: no owner named, no revenue sources stated, says sponsored content is labeled and staff may hold positions in covered assets (disclosed per article). Newsletter listing claims 25,000+ readers, twice weekly (unverified; may not be the same publication). Verdict: usable only as untrusted, scored headline data; owner and funding unknown.
- thenew.money API check (2026-11-17): no API or RSS offered. Terms ban bots, scrapers and AI agents, redistribution, AI training, and use of its data for trading signals for others (personal non-commercial research only). Disclosures: companies pay it in cash or shares; principals may hold and trade the stocks it covers. Operator: Quantum Ventures Inc. (BC, Canada). Pro terminal = waitlist, no API mentioned. Conclusion: not a News Agent source. Reminder item closed unless Tito wants a human-read-only use.

## Calendar source research (2026-11-17)
- Current news_feed.py uses an unofficial Forex Factory mirror (nfs.faireconomy.media): terms unknown, field names never verified live. Do not rely on it alone for the Lucid news rule.
- Official options found: BLS bls.ics (https://www.bls.gov/schedule/news_release/bls.ics, auto-updating, Eastern times; automated-access terms not stated on the page, check its website notices); Fed FOMC calendar page + RSS (federalreserve.gov/monetarypolicy/fomccalendars.htm, /feeds/feeds.htm); FRED API release/dates (free key; terms page not read). BLS page showed an odd Employment Situation date (Nov 4 for the November report): verify any loaded date by eye.
- Not built yet: official loader (BLS ics + Fed dates) into news_events with source tag, cross-check against the mirror, alert on disagreement. Sandbox shell cannot reach these hosts: test the parser on saved sample text, first live run on the real host.

## Official calendar loader built (2026-11-17): official_calendar.py
- BLS bls.ics (CPI, jobs report, PPI) + FOMC decision days (typed by hand, 2:00 pm ET) into news_events, source tagged official-*. Loaded with counts_as_coverage=False (new flag on lucid_rules.load_news_events) so extras never make the calendar look complete.
- cross_check raises an "attention" alert when official dates and the weekly mirror disagree. Run: `python3 service.py official-calendar` (env FOMC_DECISION_DATES=2026-12-09,...).
- Unverified: real bls.ics layout (parser is defensive; skips what it cannot parse), whether BLS allows automated fetching (check its website notices), the 2026-12-09 FOMC year (Fed page showed no year), the Forex Factory mirror's terms. Not scheduled yet; first live run on the real host, check events by eye.
- Whole suite now 180 tests (ledger 120, app 17, scorecards 9, backtest 10, audit 6, llm 7, notify 4, calendar 7). Docs say 173: update on next doc pass.

## Lucid platforms, data and news (checked 2026-11-17, mostly third-party sources)
- Lucid help center ("Other activities", support.lucidtrading.com article 11404728): bots and trade copiers allowed; you own software errors; LucidDaily red-folder news trading = hard breach (30 days no On-Demand payout); Flex/Pro/Direct may trade news. It says nothing about data feeds, platforms or a news/calendar source.
- Third-party (affiliate-driven) guides: CQG feed = Tradovate, NinjaTrader, TradingView; Rithmic feed = Quantower, Sierra Chart, Bookmap, ATAS and others. New accounts sign in to Tradovate first. Funded Daily rule: flat, no working orders from 1 min before to 1 min after listed USD high-impact events. Daily EVAL article reportedly does not state the same rule (confirm). "Red folder" is not defined and no calendar source is named.
- ACTION (needs Tito): ask Lucid support in writing which calendar/source and which events define "red folder" for LucidDaily, and whether the rule applies in the evaluation. Until answered, treat our event list (CPI, jobs, PPI, FOMC + mirror's USD high-impact) as a guess. Breaker window should stay wider than 1 minute.
- Not checked: whether Tradovate, NinjaTrader or TradingView include a news/calendar feed we may read by code; their API terms and costs.

## alphai.io checked (2026-11-17)
- Financial news + SEC filings API (REST and MCP), relevance 1-10 scores by the founder's own rubric, news metadata via GDELT, bearer-token auth. Free tier 20/min, 100/day (evaluation or non-commercial only); Basic/Pro paid. Terms (section 8.4) explicitly allow trading bots and AI agents; no scraping outside the API; no reselling on Free/Basic; AS IS, no accuracy or timeliness warranty. Operator ARDOR 0608 OOD (Bulgaria), solo founder named. ~6 min filing-to-feed lag (self-reported). No futures coverage mentioned; economic calendar exists in navigation but not described.
- Fit: later stocks phase (News Agent, filings reader). NOT for the Lucid news rule or Phase 1 futures. Untrusted data, scored on paper. Web search for "alphai.io" returns unrelated "Alpha AI" crypto-bot scam sites: unrelated, but a reason to double-check the domain.
- Not verified: scoring quality, sentiment method, free-tier terms on commercial use if we ever go live, calendar content.

## Platform and API research for Lucid (2026-11-18). Mostly vendor sources; verify before relying
- Tradovate API (official support article): needs a LIVE funded account over $1,000, the API Access add-on (price not on the official page; vendors say $25/mo) and a CME license agreement (real-time data via API ~$290-500/mo per vendor). Official page does NOT address sim or prop accounts. Vendor pages (PickMyTrade, Autoview) say prop/evaluation accounts are not eligible. => direct Tradovate API on a Lucid account is probably NOT available. Confirm with Tradovate and Lucid in writing.
- NinjaTrader 8: built for Windows (.NET 4.8); Mac only through a VM per user reports. Strategies (NinjaScript, C#) run inside the platform. External bots: CrossTrade add-on (REST + WebSocket, paid, 7-day trial, 180 req/min, 1-second quotes, history from the connected feed); it lists prop accounts but order placement on them is unconfirmed. NT's own ATI not read.
- Rithmic: R|Protocol API (WebSocket + protobuf, any language/OS), R|API+, R|Diamond. Eligibility and fees not stated; access normally through an FCM; vendors say prop accounts are not supported via Ironbeam.
- TradingView alert -> bridge (PickMyTrade etc.): vendor says ~$65/mo with TradingView Essential; failure risks (latency, missed alerts); not verified.
- Lucid help center: bots/copiers allowed; says nothing on APIs, platforms, bridges. "Trade with Integrity" bans exploiting platform mechanics or sim price errors.
- Not found: any platform news/calendar feed readable by code; paper/historical data terms per platform.
- ACTION: extend the Lucid support message: which automation routes are allowed on LucidDaily (platform API, bridge, strategy inside NinjaTrader), and which platform they recommend for it. Plan impact: Mac mini/Replit hosting may not run the execution leg (NinjaTrader = Windows).

## Data after free trials (2026-11-18)
- NinjaTrader: sim free, no time limit; real-time data free 14 days, then 10-minute delayed (forum, support staff quote); CME L1 non-professional $12/mo bundle ($4 per exchange), "free when your account is funded" (NinjaTrader pricing page); Market Replay history 90 days. Whether a second trial/demo is allowed: not stated. Whether our own app may use NT's data under the data license: NOT verified.
- Tradovate: demo = 2 weeks with free real-time data; after that unclear. Real-time data through its API needs a CME license (forum: ~$290-500/mo); orders do not. Databento mentioned as cheaper CME data route ($199/mo futures per forum; unverified).
- Chaining trials gives ~1 month at most and may breach terms: not the plan. Delayed bars are fine for daily/hourly bar strategies. Open: confirm non-professional data status for a prop-account user; confirm license covers feeding a bot.

## Decision (2026-11-18): Tito chose NinjaTrader for paper trading
- To do: install NT8 + free sim (needs Windows or a Mac VM: which does Tito have?); export real historical bars for the six micros (NT8 export to text/CSV believed possible, verify); decide bot-to-NinjaTrader link (CrossTrade-style bridge or NinjaScript); confirm data license covers an external app; Lucid written answer on automation routes. Paper phase can run on our own simulator with exported or delayed bars meanwhile.
- Also pending: "Budget and stop rules" section for the Master Plan as suggestions (blanks: total budget, evaluation attempts, paper-phase end date, hard stop date, success test).

## Tito has only a phone (2026-11-18): no NinjaTrader install possible. Data must come by API or file download to Replit.
- FirstRate Data (firstratedata.com/i/futures/MNQ, also MES, M2K): CSV zips, 1m/5m/30m/1h/1d bars, continuous series unadjusted + back-adjusted from 2019, free sample, $99.95/yr for updates after the first free month (initial price not shown). File download, no API listed.
- Databento: pay-as-you-go Python API for CME (GLBX.MDP3); pricing page did not render; free credits for new accounts NOT verified; $199/mo figure seen on a forum is for live data.
- Neither checked for personal/non-professional license terms for a bot. Backtest needs back-adjusted continuous series (rollover not handled in code).
- Next: loader for the chosen file format; test on the FirstRate free sample from the Replit shell.
- 2026-11-18: market_data.load_firstrate built (+4 tests). ASSUMES FirstRate times are US Eastern, no header, datetime,o,h,l,c,v: verify on the real free sample. NinjaTrader postponed (needs Windows/Mac VM; only for Lucid stage).

## Other prop firms with API (2026-11-18, secondary sources only; verify on each firm's own rules page)
- US STOCKS: no prop firm with API access found in any list checked. Not confirmed either way.
- CRYPTO: HyroTrader (Bybit/BloFin demo API, own strategy only, no copying; terms changed 2026-09-29), E8 Markets perps (terms ban bots but API docs exist: conflict), Velotrade (self-promoted; full API claimed). Crypto Fund Trader: monitor-only key.
- FUTURES with API: Topstep ($29/mo API, personal device not VPS), Bulenox ($100/mo third-party API), MyFundedFutures (automation allowed, ~200 trades/day), Tradeify (live accounts only per one source). Apex/TakeProfitTrader ban bots. Lucid: not covered by these sources.
- Sources are mostly firms/vendors selling something (PickMyTrade, Velotrade); BestProps says it has no sponsors (unverified).

## Second prop firm (Tito, 2026-11-19): may open accounts at a separate firm, with a different strategy and maybe a different ticker.
- Needs: that firm's own rule set loaded (lucid_rules is Lucid-only), confirm bots/API allowed there, its own account row + limits.
- Cross-firm: ledger's across-accounts check should cover ALL accounts, not just one firm. Many firms ban hedging/opposing trades even across firms (verify each).
- Different ticker is not automatically a different bet (MNQ/MES/NQ/ES move together): use correlation_groups.
- Each extra strategy raises the variants count / required t-stat. Keep a separate scorecard per strategy+account.

## Expansion gate built (2026-11-19): `python3 service.py expansion [FIRM]` (default Lucid)
- Says READY or NOT YET with every reason. Gates: firm rules recorded <30 days, account cap room, a strategy passing the scorecard test, payouts > fees on a prop account (turn off with require_payout=False in code), no prop-rule breach in 30 days, no open urgent/attention notes, backup <24h. Writes one info note when ready.
- A pass is not proof of an edge. It never adds accounts. NOT scheduled and not on the dashboard yet. Tests: +10 (suite now 190 incl. backtest; docs say 180).
- 2026-11-19: expansion check is now a dashboard button (Controls card 'Add another prop account?', firm box + 'Check if ready', POST /expansion). +1 test. Still not scheduled.
- 2026-11-19: real dashboard restyled to match the mockup (dark theme, phone width, tables scroll, big buttons); banner shows LIVE with account names if any live account exists, else PAPER. +1 test. Not yet uploaded to Replit.

## Realistic costs built (2026-11-19, change 1 of 4 from "what I'd add or change")
- paper_broker: STOP_EXTRA_TICKS (stops fill worse) and VOL_SLIP_BAR_TICKS (wilder bars slip more); both OFF by default so live paper behavior is unchanged: turn on deliberately.
- backtest.PROFILES optimistic/base/pessimistic + cost_stress(): same strategy under all three; verdict "survives" only if still profitable under pessimistic. `python3 service.py cost-stress FILE INSTRUMENT` runs it on a FirstRate file.
- ALL cost numbers still placeholders (fees 50/100/150 cents per side, 1-2 ticks). Real fees must come from the platform/Lucid. Not yet a gate in expansion.py or scorecards.
- Still to do from the list: holdout period, spending tracker, docs test-count update.

## Holdout built (2026-11-19, change 2 of 4)
- backtest.split_holdout(bars, 0.2): tune and walk-forward on the first 80% ONLY. backtest.holdout_test: one look at the last 20% per strategy name; second look same name REFUSED; each look at the same holdout (any name) raises the required t. Logged in log_events (actor 'holdout'). Passes only if over the stats bar AND positive under pessimistic (placeholder) costs.
- `python3 service.py holdout FILE INST NAME` (default trend params). Tuning code does NOT yet auto-restrict itself to dev bars: using split_holdout is on whoever runs the tuning. Not yet a gate in expansion.py. Still to do: spending tracker, docs test-count update.

## Spending tracker built (2026-11-19, change 3 of 4)
- spend.py: set_plan (budget, hard stop date, warn %), record_cost (hosting/data/api/tools/reset/evaluation/other), status. Ledger eval_fee entries and payouts count automatically (prop_net_result view). States: ok / warning / over / past stop date / no plan.
- Dashboard: Spending card (set plan, log a cost) + red/amber banner at the top when warning, over or past the stop date. `python3 service.py spend [plan B DATE | cost $ CATEGORY "what"]`.
- Audit raises a note (urgent when over/past stop) and the expansion check has a new gate 8 (plan set and within budget).
- Costs outside the ledger are logged by hand (no auto-import). Plan/costs live in log_events (actor 'spend'), no new tables.
- !! RISK FOUND: setup_paper.init_db only runs ledger_schema.sql when the DB has no 'accounts' table. A DB that already exists on Replit will NOT get tables added in later versions. First deploy on a fresh DB is fine; any future new table needs a migration step. Build a migration (CREATE ... IF NOT EXISTS pass) before the schema changes again.
- Still to do from the list: docs test-count update (now 220+ tests incl. backtest). Mockup does not show the Spending card yet.

## Prompt versions and eval gate (2026-11-20)
Idea taken from Notion's "A New Shape for Work" (versioned prompts + evals; start simple, watch real failures; shadow run first).
- prompt_versions.py: every LLM instruction text has versions with status testing -> production -> retired. Promotion is refused unless the latest eval run passed every case and had at least 5 cases. Editing text = a new version that needs its own tests. Old production version is retired, switching back is one promote.
- llm_agent.py uses the production header if one exists, otherwise the built-in text; the model-call note records which version was used.
- service.py prompts [register FILE | promote N]. No new tables (log_events, actor 'prompt'), so no migration needed.
- NOT done: the real eval cases for the review prompt (needs recorded sample proposals and what a good answer looks like); the evals call the model, so they cost API money and belong in the spend plan. Until cases exist, nothing can be promoted and the built-in text stays in use.
- Deliberately not taken from the guide: its push toward autonomy (it says automate where mistakes are cheap; trading is not that), Notion itself, the shared-team factory idea.

## Evaluation pass simulator (2026-11-21)
- prop_eval_sim.py + `service.py eval-sim FILE INST [FEE]`: draws fake evaluation attempts (whole days in blocks of 5, seeded) from a strategy's own trades and applies daily loss, trailing drawdown with Lucid's lock, profit target, minimum days, time limit and consistency together; also shows the pass rate with each rule ignored, and expected fees per pass. Refuses under 60 trading days of history.
- Uses the Lucid 50K Daily numbers already in lucid_rules.DAILY_SIZES (not re-verified today). Minimum days, time limit and consistency are off unless set; confirm on Lucid's page whether any apply.
- Limits: realized trades only (intraday dips inside a trade are missed, so pass rates run optimistic); assumes future days look like past days; needs real FirstRate history, which has not been loaded yet. The result is information, not a gate: it is not yet wired into the expansion check or the scorecards.

## Lucid practice account command (2026-11-21)
- `service.py lucid-account NAME SIZE INST=N CHECKED_ON`: creates a LucidDaily account in prop_sim mode (no real money) from lucid_rules.DAILY_SIZES. Checked by hand on a temp ledger (account created; 75K size refused); no unit test yet.
- The real dashboard has no "Add a prop firm account" button (only the mockup does); this command is the only way for now.

## Money made and Account page (2026-11-21)
- money_made.py: trading results (realized profit and loss, fees, funding) by today / last 7 days / this month / all time, and by instrument with best and worst. Display only. Deposits, withdrawals, payouts, evaluation fees and prop capital are not counted; open profit and loss is not counted. Days follow America/Los_Angeles. Paper and live are never added together (separate rows on Home).
- dashboard.py: Home has a "Money made" card; account names link to /account/<id> (new page: totals, by-instrument table, banner by mode). Phone width checked by screenshot.
- Still not built from the mockup: separate Decisions page, left menu / account switcher, "your share" of prop profits (a decision still open), two-step login, and a button to add a prop account. Instrument names come from the order, falling back to the entry's asset; round-trip counts come from scorecards.round_trips.

## Decisions page (built 2026-11-21)
- /decisions: every order approved/refused with reasons, plus "chose not to trade" notes. Filters by account and decision. Read only, Los Angeles time.
- REMINDER for Tito: he wants to ask me for instructions for Replit (or Replit Agent) to build/run our project. Raise it again.
- Extra AI API: seam exists (any object with complete(prompt,max_tokens)->(text,tin,tout)). Gaps: service.py _wrap hardcodes AnthropicClient; one global price/cap config; one key env var. Offered a make_client() selector, not built.

## Scorecards page (built 2026-11-21)
- /scorecards: one card per bot and market: trades vs 30 needed, total, win rate, average win/loss, expectancy, biggest drawdown, t-statistic vs the required bar, variants tested, resampled chance of hitting the drawdown limit. Read only. Linked from Home.
- Tested with fake stats and an empty ledger; not yet seen with real trades. Next page: Improvements.

## Improvements page (built 2026-11-21)
- /improvements: notes grouped urgent / attention / info, filters by status and area, Copy for Claude, Done, Dismiss, write a note. Buttons return to this page (only "/" and "/improvements" allowed as return targets). 256 tests pass.
- Next in UI_PLAN.md: left menu and account switcher, then "your share" view, then two-step login.

## Menu and account switcher (built 2026-11-21)
- Every page (except login) shows Home / Decisions / Scorecards / Improvements and an account dropdown (/switch?account=ID opens /account/ID, 404 if unknown). Current page highlighted. Phone-style row, not a side drawer. 260 tests pass.
- Next: 'your share' of prop profits (needs Tito's decision on how to show it), two-step login before any live money.

## Your share page (built 2026-11-21)
- /share: prop accounts only. Recorded payouts and eval fees per account with net, plus an ESTIMATED share = trading result x split % typed in the page (default 90, NOT a verified Lucid number; not stored). Losses estimate $0. 264 tests pass.
- Open: confirm Lucid's real profit split and how payouts are recorded (gross vs after split) before trusting the Paid-to-you column. Next: two-step login.

## Two-step login (built 2026-11-21)
- totp.py (standard library, works with any authenticator app). Run `python3 service.py totp-new`, add the key to your app, set DASH_TOTP_SECRET in Replit Secrets, restart. Login then needs the access token AND the 6-digit code; a code works once; 5 wrong tries lock login for 60 seconds (resets on restart; in memory).
- Home shows a red NO TWO-STEP LOGIN banner if a live account exists without it. It warns; it does not block. Must be ON before any live money.
- Not done: a lost phone needs the key stored somewhere safe (password manager) or secret changed on the host. No recovery codes.

## make_client() provider switch (built 2026-11-21)
- llm_agent.make_client() picks the AI service by LLM_PROVIDER (default anthropic). service.py _wrap uses it. Unknown name = unavailable = entries skipped (fail closed).
- Each client carries its own `provider` name and `prices` (PLACEHOLDERS); spend notes now record the provider. Explicit caps still override.
- To add Gemini or any other: write a client class (complete(prompt,max_tokens)->(text,tin,tout)), its own key env var, then register_provider("gemini", Cls). NOT built: no provider-specific code beyond Anthropic. Rotate the exposed Gemini key before using one. Spend category for a new API still to decide. 279 tests pass.

## Replit files and instruction docs (2026-11-21)
- Added requirements.txt (flask) and start.sh (init, runner only if BARS_CSV set, dashboard on 0.0.0.0:8080; data in ./data). Smoke-tested in a clean copy: dashboard answered 200 on /login.
- Docs written: "Replit: Setup Instructions" and "Your To-Do List (only you can do these)". The Replit reminder is done.
- NOT verified: Replit menu names, Reserved VM sizes/prices, whether ledger.db survives restarts/redeploys (restart test), whether deployment secrets carry over. Flask dev server is not production-grade: swap before live money.

## Ideas from hft.md (2026-11-22, unverified, page claims only)
- No free real-time CME futures data exists; the live feed likely comes from the platform Lucid supports (ask: NinjaTrader/Tradovate/Rithmic allowed? monthly data cost?). Added to the Lucid questions in the To-Do doc.
- NinjaTrader free sim = candidate paper platform. QuantConnect LEAN / NautilusTrader = second-opinion backtest. QuantStats = cross-check of Scorecards math. None built.
- Skip: unofficial TradingView tools and scrapers, MCP servers that place orders (must go through the breaker), AGPL/Commons Clause tools.
