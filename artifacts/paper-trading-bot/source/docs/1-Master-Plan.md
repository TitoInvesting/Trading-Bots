# Trading Bots Master Plan

Nov 8, 2026 · @Tito

A multi-agent bot system that predicts and logs first, paper trades futures and crypto futures next, and goes live only on your manual go-ahead.

## Scope and rollout

The goal is side income, not money you need to survive. Primary tickers so far: AAPL, XSP, NVDA.

1. **Futures and crypto futures first**, on paper. Leaning toward NinjaTrader (free sim incl. Bitcoin, Micro Bitcoin and Micro Ether futures); Webull also offers futures incl. Coinbase Derivatives crypto futures. Neither's bot/API access is verified yet. Phase 1 is now several Lucid Trading 50K Daily futures accounts; the paper platform and data source are still undecided.
2. **Regular stocks next**, narrowed to one sector first (sector still to be chosen). Bots also screen dividend-paying stocks (yield, payout history, payout-ratio sustainability).
3. **Options later.**
4. **Gold and silver** are further out and optional.
5. **Crypto and forex are deferred**, maybe Phase 2. No more markets beyond these. Stock shorting is left out for now. Bonds are optional, with no timeline.

- **Leverage rule:** paper only until your manual go-ahead, then a hard-capped, isolated budget.
- **Crypto:** sticks to BTC, DOGE, ETH and SOL, avoids meme coins, and avoids roughly 8 pm to 4 am ET and weekends for liquidity.
- **Nasdaq 23/5 trading** starts around Dec 6, 2026 (9 pm to 4 am ET) and may extend the crypto liquidity-window logic to stocks.
- **Scrapped or deprioritized:** copytrading (scrapped entirely); tax optimization such as S-Corp, TTS and Section 475 (deprioritized).
- **Excluded:** LBO modeling; weather inside the trading clusters (weather is its own Polymarket student).
- **Timeline:** 1 to 2 years, partly waiting for agent tooling to mature; most logic is API-driven and does not depend on it.
- **Tax note:** Section 1256 (60/40 federal) may apply to qualifying regulated futures and index options like XSP. Ask a CPA.

## Architecture

Each market gets its own cluster of agents, all feeding one shared hub. Money limits live in code, never in the model.

- **Per-market Trader clusters:** a Math Agent (quant and fundamental), News Agent (headlines, sentiment, macro; no Discord, no image reading; source still to be chosen; principle is to follow the money: institutional flows, funds, insiders, large trades over headline sentiment), Pattern Agent (technical), and its own Decision Agent. There is no single shared Decision Agent.
- **Shared hub:** blackboard-style signal objects (market, asset, signal type, confidence, timestamp, supporting data, expiry) with confidence decay and cross-market visibility. Comms options researched: Relaycast, openclaw-team-bus, AgentLink.
- **Brain, body, memory:** a Claude API model is the brain; app code is the body (data fetching, scheduling, ledger, caps, circuit breakers, logging, order placement where allowed); a database is the memory, since models are stateless. Models can be swapped, including a local model later, without losing data, logs or rules. If the brain thinks a code change is needed, it tells you what and why; it does not change code itself.
- **Log everything**, for every market, agent and bot including the Polymarket ones: every prediction, decision, trade or bet, amount, price or odds, fee, deposit, transfer, withdrawal, config change, manual instruction, outcome and error, with date, time, asset, strategy tag and reasoning. The ledger doubles as the tax record. It is append-only and never silently edited; mistakes are logged, not hidden. Logs must be readable enough that a replaced bot can continue.
- **Dashboard and control panel:** lets you tell the bots things only you know (switching brokers, budget change, withdrawal, pausing a market).
- **Pause switch:** one button stops every bot, with per-market pauses too, all logged.
- **Weekly report:** plain-language summary of predictions, outcomes, scorecard changes and lessons.
- **Compute tiers:** cheap non-LLM checks gate any API call, a cheaper Claude model handles routine scans including news, and a stronger one makes decisions. Scan cadence is event-driven rather than fixed 5-minute polling, per agent; not finalized.
- **Capital isolation:** no agent can request or move capital from another; separate accounts and API keys per market; reallocation is manual only.

## Capital, risk and prop firm

The likely starting live budget is $1,000, enforced by an internal ledger that ignores platform-reported balances (paper accounts show inflated funds).

- **Circuit breaker:** refuses any trade beyond the remaining budget. This is hard-coded, not left to LLM judgment.
- **Withdrawals** are a distinct manual ledger event, not a loss. They reset the compounding sizing baseline without polluting calibration stats. Manual trigger for now; automatic withdrawal is a possible future option you decide.
- **Sizing** compounds with the current balance; Kelly is the formal version.
- **Risk framework** is not yet defined for the stocks and crypto phase. The old $250 per trade, 25% and 7 to 14 DTE figures were options-specific.
- **Hard per-instrument contract cap** in the circuit breaker (for example 15 NQ instead of 15 MNQ cost a trader about $6K in seconds).

* **Percent defaults for paper (your 2026-10-28 values):** 3% risk per trade, 8% daily loss, 25% max drawdown. These are loose, so revisit them and run a risk-of-ruin check before live money.
* **Live budget and prop accounts:** the likely $1,000 live budget is separate from the prop account plan below, which is sized by the firm's rules.

### Prop firm plan

- **Decision (2026-11-05): Lucid Trading.** One-time evaluation fee and a written bot policy. You may still hear back from FTMO, which you were researching yourself. Topstep and Vest Markets are ruled out.
- **Prerequisite:** a prop firm is an option only after paper results show an edge. The ledger should simulate the firm's drawdown (trailing or end of day) and daily-loss limits during paper trading, so you know a strategy would pass before paying for an evaluation.
- **Still to confirm in writing:** that AI-signal bots are allowed, cloud server use, and funded-account replacement cost. Both firms' funded accounts are simulated.
- **Several accounts:** each prop account is its own ledger account with its own limits and logs. Copies of one strategy are a single statistical sample, not several. Identical trades multiply exposure and fees, and a bug fails every account at once. Start with one account, add more after it passes and pays out, and never run opposing trades across accounts.
- **Account limits (Lucid support article, 2026-08-26):** up to 10 active evaluation and funded accounts combined, up to 5 funded, LucidLive up to 5 separately, per household. Copiers are permitted; hedging across accounts is banned.
- **FTMO FAQ:** no limit on number of accounts, but total capital is capped at $400,000 per trader across accounts. The page does not clearly name FTMO Futures; confirm. Copying across your own accounts is allowed.
- **Lessons borrowed from a prop trader's videos** (self-reported income, sells mentorship, manual trader): treat each evaluation as a rule set and read the full help center; judge accounts by payouts minus fees; keep risk of ruin small (about 0.5%, from your own simulations); start small; many smaller accounts beat one big one; spread across firms; adapt strategies to account size; take payouts when available as a deliberate, logged decision; expect caps and rules to change.

* **Posture (2026-11-08):** you are starting with futures and will more than likely use a prop firm with a significant amount of capital, without going all out. Start with one account, not necessarily the largest.
* **Limits come from the firm:** each prop account's daily-loss, drawdown and contract limits are dollar figures from that firm's own rules, tighter than the percent defaults above, and are stored in `prop_rule_sets`. Because the funded accounts are simulated, the money at risk is mainly evaluation fees and resets.

## Learning loop and graduation to live

The bots remain students: mistakes are okay, every decision is logged with its outcome, and calibration is checked against results. "Insufficient data" is a valid answer. Bots must understand strategies, not just apply labels.

- **Meta/Audit Agent** watches system-wide calibration and reports best and worst performers. It should take the efficient-market hypothesis seriously, since that is the strongest counterargument to the whole project.
- **Per-strategy scorecards** by market and market condition (win rate, average risk-reward, sample size). A strategy needs a minimum sample before it counts, which guards against Simpson's Paradox and lucky streaks. Scorecards are not blended.
- **Statistics rule:** a strategy counts only when its t-statistic passes a threshold (t is about Sharpe times the square root of years; a Sharpe of 1 needs about 4 years for t of about 2).
- **Risk-of-ruin check** in the ledger before sizing. Cutting size beats improving Sharpe.
- **Variant counter:** every strategy variant tested is counted, so the scorecard discounts multiple testing.
- **How a bot learns:** logged outcomes, scorecards, calibration, notes fed into prompts, parameter tuning and backtests, optional retrained ML models. The LLM itself is not retrained.

### Graduation to live (advisory only)

Calibration accuracy, no repeated mistake types, results across varied conditions, risk discipline in drawdown, and Meta/Audit sign-off. **You always make the final live or no-live call.**

## Budget and stop rules

Added 2026-11-19. Fill in the blanks before you start in the first week of 2027. Decide these while calm, not in the middle of a losing streak.

| Item | Your answer | Notes |
| --- | --- | --- |
| Total you can lose without it hurting | $550 | Evaluation fees, resets, data, tools and API costs. Only money you could lose entirely. Note, not an answer: a rough example is $700 to $1,200 over 6 months for one account with 3 evaluation attempts. Prices are unverified. |
| Monthly running costs | $30 / mo max | Hosting, data feed, model API. Note, not an answer: a rough example is $48 to $128 a month during paper trading (Replit, server, data, model use). Prices are unverified. |
| Evaluation attempts allowed | 3 attempts | Each failed attempt is a cost, not a setback to chase. Note, not an answer: Lucid 50K Daily is listed at about $136 per attempt (check Lucid's own page). Reset and funded-account fees not found. Many people need several attempts. |
| Paper phase end date | March 31, 2027 | Not before each strategy has 30+ logged trades. |
| Hard stop date | June 30, 2027 | If no strategy has passed the scorecard test by then, stop paying for evaluations and review. |
| Success test | Net positive after all costs by September 30, 2027 | For example: payouts minus all costs above zero after a set number of months. |

- **Spending rule:** once the total budget is spent, no new evaluation fees.
- **Stop rule:** if the hard stop date passes with no proven strategy, pause new evaluations and review the whole plan.
- **Scoring rule:** judge results by payouts minus all costs, not by how many accounts passed.
- **Changing these answers:** wait 24 hours and log the reason, so a bad week cannot rewrite the rules.

## Study curriculum

Added 2026-11-08. The bots study six areas in this order, with futures and crypto futures on paper first. They treat these as concepts to understand, not labels to apply. Raw book text stays out of the bots' reference library for copyright reasons; concept notes only.

| Order | Area | Topics | Materials |
| --- | --- | --- | --- |
| 1 | Risk and position sizing | Kelly, risk of ruin, drawdown, volatility-based sizing, VaR | Chan, *Quantitative Trading* (money management); Vince, *The Mathematics of Money Management*; Thorp's free Kelly papers |
| 2 | Backtesting and statistical validity | Overfitting, walk-forward, Sharpe and t-stats, deflated Sharpe, multiple-testing correction | López de Prado, *Advances in Financial Machine Learning*; Bailey and López de Prado papers on SSRN ("deflated Sharpe ratio", "probability of backtest overfitting") |
| 3 | Futures and derivatives | Contract specs, margin, rollover, term structure, Black-Scholes and greeks (options later) | Hull, *Options, Futures, and Other Derivatives*; Natenberg, *Option Volatility and Pricing*; CME Group Institute free courses |
| 4 | Quant strategy design | Momentum, mean reversion, pairs trading, ARIMA and GARCH, regime detection (HMM) | Chan, *Algorithmic Trading*; Jansen, *Machine Learning for Algorithmic Trading* (code on GitHub); QuantStart and QuantConnect tutorials |
| 5 | Market microstructure and execution | Order types, slippage, fees, liquidity, order flow | Harris, *Trading and Exchanges*; NinjaTrader and Webull API and paper-trading docs |
| 6 | Bot engineering | Ledgers and logging, idempotent orders, scheduling, Postgres, Docker | Anthropic API docs (docs.claude.com); Alpaca API docs as a broker-API design reference; official Postgres and Docker docs |

Free starting points: Damodaran's NYU Stern YouTube lectures (valuation, for the later stocks phase), and the CME free courses plus the Chan and López de Prado papers for futures and risk. A 12-week study plan matched to the paper-trading timeline has been offered but not yet requested.

## Security, hardware and hosting

A public Replit app is the likely starting point. Verify Replit features and pricing before relying on them.

### Security design v1

- Login (ideally with 2FA) on everything that shows data or changes settings; the public part is read-only.
- API keys in Replit Secrets, in a private project, with least-privilege keys (trade-only, no withdrawals).
- Budget caps in the ledger, plus per-market accounts where possible.
- Everything the News Agent reads is data, never commands, and it can never change budgets or settings.
- 2FA on Replit, brokers, Polymarket and email; logging and watchdog alerts.
- If Replit cannot meet these, use a small VPS.
- A **Security Agent** is under consideration for scam and manipulation monitoring (spoofing, wash trading), plus baseline scam awareness in every bot.
- Computer-use frameworks such as OpenClaw are likely unnecessary, since the system is API-based. OpenClaw has real security issues, including the 2026 "ClawHavoc" supply-chain attack.

### Hardware

- **Confirmed:** a Mac, not a PC, mainly for cost and power efficiency; a single Mac mini.
- Claude via API does the thinking (a Fable-class model; final choice once real API costs are known).
- Local AI models remain a consideration, not a decision. If chosen, RAM is the main spec; avoid the minimum configuration.
- The app will run on a Mac in the future, so keep it portable: Docker with Apple Silicon (ARM) support, config outside code, database separate. Plan always-on Mac settings then.

### Hosting path

- **Now:** Replit (likely, not certain) or a small VPS (Railway or Render as alternatives). Estimated $30 to $80 per month for API, hosting and database; an estimate, not a quote.
- **Later:** hub as Postgres (Supabase or Railway); homelab as a mega-project (dedicated boxes per market, no cloud fees; you take on uptime and security; hardware undecided, such as used OptiPlex, ThinkCentre Tiny or EliteDesk, or Beelink and Minisforum at $60 to $150 per unit).
- **Keep-awake on Replit:** use a Deployment that stays running (Reserved VM runs continuously; Autoscale scales to zero; Scheduled runs on cron), not a free workspace. Uptime pings such as UptimeRobot are only a backup. Use heartbeat and watchdog alerts, keep all state in the database, make order placement idempotent, and schedule time-critical jobs (the 7 to 8 pm PT weather window).
- **Migration (app to homelab or cloud):** keep data separate from compute (SQLite first, Postgres later), config in environment variables, containerize early with Docker. Migrate by exporting the database, deploying the same containers, updating config, running old and new in parallel, verifying, then retiring the old one.
- A personal computer is fine for paper trading only.

## Brokers and execution platforms

Paper trading comes first everywhere. Several platform details are unverified and are marked as such.

| Platform | What is known | Open question |
| --- | --- | --- |
| Webull | You think you will use it for everything, including paper trading. Offers futures incl. Coinbase Derivatives crypto futures. | Whether its paper account covers crypto derivatives and whether it has a bot API (a headline mentions Webull OpenAPI multi-asset paper simulation; the page did not load). |
| NinjaTrader | Leaning toward it for futures. Free sim with no time limit, including Bitcoin, Micro Bitcoin and Micro Ether futures; live data only for the first 14 days. | Bot and API access not verified. |
| Robinhood Agentic Trading | Official. Agents connect through Robinhood's MCP server, with a separate Agentic Account and its own budget; trade approvals on by default; Robinhood disclaims agent errors. Launched May 2026 stocks-only; its page now lists equities, options and crypto tools (checked 2026-10-21). **No paper trading**, so go live there only when ready. | Withdrawal permissions unaddressed; verify before connecting. Unofficial wrappers such as `robin_stocks` violate its terms. |
| Trayd MCP | Connected for portfolio viewing and order execution. | n/a |
| Alpaca, Interactive Brokers, TradingView | Alternatives with paper APIs or paper trading. | Not chosen. |
| Coinbase | Offers US-regulated BTC and ETH futures, including perpetual-style (found 2026-10-19). | Not chosen. |

Crypto derivatives replace regular crypto trading in the plan.

## Governing principles and strategy library

Principles shape how the bots read every signal. The library below is deferred: applicability per market and a trim pass happen at build time, defaulting to stocks first.

### Principles

- **Context over patterns:** patterns do not predict the market, context does. Markets are forward-looking (priced in, buy the rumor and sell the news; the market loves hope and investors hate uncertainty). Growth acceleration beats deceleration; low short-term profit or dividends can mean reinvestment; fear and greed drive price.
- **Avoid greed:** no oversizing after wins, no holding winners too long, no dropping the risk-reward rule. The CNN Fear and Greed Index is a gauge.
- **Boring is better:** billionaires favor uncorrelated, inflation-hedged assets such as farmland. The Juglar cycle (about 7 to 11 years, a credit cycle) says to trade with the regime. The debasement trade (fiat versus scarce assets) is a lens.
- **Guardrails:** Focalism and Simpson's Paradox. The efficient-market hypothesis is the strongest counterargument to the whole project.
- **Books** (concepts and notes only): Keynes, Adam Smith, Murphy, Nison, Douglas, Schwager, López de Prado, Chan, Natenberg, Dalio, Sterling, Ravenshaw, Hale, Lewis (*Flash Boys*, outdated), Jansen, Neftci, Chen and Tsang, Hand, Christian, Hull, Crack, Joshi, Soros, Grover; an ML pairs-trading book (Springer); the video "Master Trading Psychology Under 83 Minutes."

### Strategy and concept library

- **Fundamental and quant (stocks):** three-statement model, multiples (P/E, EV/EBITDA), dilution, leadership quality, Buffett indicator, a 2-minute earnings check.
- **News sources:** militarytimes.com for war and defense deal news that mainstream media covers less; cross-check against filings and official contract announcements before acting.
- **Pre-crash checklist:** falling volume on rallies, insider selling, decelerating growth with rising price, repeated resistance failure, debt outpacing cash flow, RSI overbought, analyst target cuts.
- **Macro (News Agent):** CPI, unemployment, Fed, GDP; FOMC (tone matters more than the decision); Schedule 13D (about 6% excess return, verified); lockups; "Sell in May"; Yom Kippur and Rosh Hashanah (mild, low weight); war economy; repo market; petrodollar and de-dollarization lens (the claim that specific wars defended it is contested); risk-off signals. **Yield curve inversion** preceded every US recession of the last 50 years (6 to 24 month lag): a regime signal, not a timing tool.
- **Technical toolkit:** VWAP and TWAP, EMAs, support and resistance, volume, Bollinger, Fibonacci, pivots, RSI and MACD divergence, ADX, relative volume, 3-indicator confluence, multi-timeframe, order flow, volume profile, CVD, GEX, COT, open interest, mean reversion, momentum, supply and demand, pullbacks, opening range breakout (needs care in 24/7 crypto), gap fill, auction market theory, short squeezes, arbitrage.
- **Smart Money and ICT:** ICT, SMC, TheStrat, BOS, CHoCH and MSS, order blocks, FVG, liquidity sweeps, premium and discount, killzones, Power of Three, MMXM, quarterly theory, OTE, PDH and PDL, NY and London open.
- **Chart patterns and candlesticks:** Heikin Ashi, Renko, point and figure; flags, pennants, triangles, wedges, head and shoulders, double and triple tops and bottoms, cup and handle, channels, island reversal; hammer, shooting star, doji family, engulfing, harami, stars, soldiers and crows.
- **Styles:** DCA, buy and hold, swing, day, scalping, event-driven, HFT, algorithmic, latency arbitrage, institutional, market makers.
- **Risk and position management:** sizing, automated risk orders, risk-reward, Kelly, spreads, theta decay, exit checklist, journaling, weekly review, trading plan.
- **Options and futures (later):** Black-Scholes, greeks, GEX, volatility smile, VIX expiration, OpEx, triple witching, footprint charts, net premium flow, Wheel flaws, LEAPs, covered calls. Futures signals: 12-month momentum, price versus SMA200, SMA and EMA 50/200, OLS 252 slope.
- **Foundational theory:** Black-Scholes, EMH, Markowitz, CAPM, APT, Agency Theory, Limits to Arbitrage (why mispricings persist).
- **Advanced quant, ML and math:** GARCH, binomial tree, VaR, factor models, Kalman, HMM, Heston, Vasicek, SABR, copulas, ARIMA, PCA, risk parity, Avellaneda-Stoikov, Monte Carlo; regression, SVM, K-means, KNN, random forest, decision tree; calculus, optimization, time series, statistics, linear algebra; kdb+/q, C++, Python, SQL.
- **Mistakes to avoid:** overtrading, revenge trading, no stop loss, risking too much, chasing, emotional trading, overleveraging, holding losers, booking profits early, not journaling, copying blindly, ignoring backtests, news or risk, low-quality setups, trading tired, impatience, overconfidence, quitting too soon, Focalism.
- **Crypto scam awareness:** pump and dump, rug pulls, wallet drainers, phishing, fake exchanges, apps and bots, seed phrase theft, giveaway scams, Ponzi schemes, fake DeFi, signal scams, impersonation and celebrity hype.

## Polymarket students and later markets

Each Polymarket idea is its own student with its own isolated budget and ledger. You place any bets yourself; the bots predict, then look up the resolved outcome and log it. All are advisory only.

### Weather (KSFO and KLAX daily high)

- Predicts the highest temperature for a day at each airport, builds on the LAX and SFO weather dashboard (7 to 8 pm PT optimal window), and reuses its learning loop.
- **No paper testing:** live from the start, so the isolated budget and ledger cap is the safeguard.
- Resolution is the NWS Climatological Report (Daily), in 2-degree-F buckets, one market per bucket, placed the day before. The bot outputs a probability per bucket and compares it with the market odds; the edge is the gap. Per-station scorecards for KSFO and KLAX. Open: NWS report timing and revisions.

### Bitcoin Up or Down (5-minute)

- Its own dedicated agent calls up or down per window with a confidence, logged and scored against resolution. Signals are tested with the Crypto cluster; paper-test first; you can place these bets in California.
- Open: fees and spread versus roughly 50/50 odds, resolution source and timing, and whether any edge exists at 5 minutes (efficient-market caution).

### Sports (smart-money signal)

- A read-only signal from top-trader tracking, separate from the other Polymarket ideas. Data comes from Polymarket's public Data API (no key, rate limited; checked 2026-10-18). Rank wallets per sport or league, drop market makers, and score each wallet on entry price versus closing price after fees, with a minimum sample. The News Agent adds injuries and lineups.
- Cautions: wallets are not people, volume is not skill, and survivorship bias applies. Check first whether Polymarket sports markets are open to you in California (not verified).

### Perps (future, optional)

- You are a dual citizen (Salvadoran) and plan Polymarket perps under that identity, in the future, only when physically in El Salvador. Eligibility is by location when placing orders; operating machines there from California or using a VPN counts as trading from the US and is not part of the plan. Re-check terms, including US-person language.
- Leveraged (up to 20x advertised): manual go-ahead, hard-capped isolated budget, advisory bot, no bot transfers or withdrawals, mandatory stop-loss. Score by risk-adjusted P&L (return, max drawdown, fees and funding, liquidation distance), not hit rate.
- Homelab stays US-based; perps execution would come from a small machine in El Salvador, with the host and location logged for every order.
- Tax: as a US citizen you are still taxed on worldwide income. Consult a CPA who handles citizens abroad before moving any assets.

### Later markets (interest only, not committed)

- **European markets** (Euronext, LSE, Eurex): revisit after futures and crypto futures paper results. Liquidity is far below the US with wider spreads; UK stamp duty is 0.5% on buys; France and Italy have transaction taxes on some stocks; foreign dividend withholding applies; US residents generally cannot buy Europe-listed UCITS ETFs. Verify before acting.
- **Bonds and Treasuries:** an optional idea with no timeline ("if, and who knows when"), not a commitment. You are more interested in individual bonds than futures or ETFs; how a bot trades individual bonds is still to research. Treasury futures would sit in the futures cluster, paper first.
- **Also noted:** Fundrise (illiquid; research-style agent), Forex, pre-IPO market, and general prediction markets.

## Future agents

Added 2026-11-08. These sit beside the trading clusters and are advisory only: they report and recommend, you act, and every action is a ledger event.

| Agent | Job |
| --- | --- |
| Risk watchdog | Alerts on drawdown, margin, concentration and prop daily-loss limits across all accounts |
| Tax helper | Totals gains by type (including the Section 1256 split) and tracks tax-lot cost basis, then hands your CPA a clean summary |
| Filings reader | Reads SEC filings: Form 4 insider buys, 13D stakes, 8-Ks and earnings reports |
| Research agent | Proposes and backtests strategy variants and feeds the variant counter |
| Cash and allocation agent | Decides where idle cash sits and how capital is split across accounts (below) |
| Execution analyst | Measures slippage, fees and fill quality, to check whether a paper edge survives real trading |
| Regime classifier | Labels the market (trending, choppy, risk-off) so scorecards compare strategies in like conditions |
| Options income (later) | Covered calls and similar, paper first |

### Cash and allocation agent

It manages money that is not currently at work. It works slowly (weekly or monthly) and produces no trade signals.

- **Inputs:** ledger balances per account, each account's budget cap, withdrawals, upcoming costs such as prop evaluation fees, and drawdown status from the risk watchdog.
- **Outputs:** written recommendations only, for example "futures account is above its target share, consider withdrawing profits" or "stocks account is idle, consider leaving it unfunded." You move any money.
- **Capital isolation stays intact:** it cannot request or move capital between markets. Reallocation remains manual, and each move is logged as a ledger event.
- **Idle cash:** suggests where cash waits (money market, Treasury bills, or a high-yield savings account) instead of sitting unused in a broker account. Treasury interest is exempt from state tax.
- **Withdrawal discipline:** flags when profits should come out, tying into the withdrawal rule that resets the sizing baseline.
- **Starts simple:** rules and a report, no machine learning.
- **Bonds are optional:** it works with cash and T-bills alone. Individual bonds are an "if, and who knows when" idea, not a dependency.

### Safeguards and tools

Added 2026-11-08, also advisory only.

| Tool | Job |
| --- | --- |
| Event blackout guard | Blocks trading around high-impact events (FOMC, CPI, jobs report); matters most for futures |
| Rule-change watcher | Checks the prop firms' help centers (Lucid, later FTMO) and flags changes to rules and caps |
| Stress tester | Replays strategies through past shocks (March 2020, 2022 rate hikes, crypto crashes) to see drawdown and risk of ruin before an edge counts |
| Data health monitor | Catches stale prices, missing candles and broken API feeds so bots never decide on bad data |
| Override scorecard | Logs each manual override and scores whether it helped or hurt |
| Cost tracker | Compares API spend per decision with the profit it produced, to decide when cheaper models are enough |
| Teach-back mode | Each bot explains its decision in plain language, tied to the study curriculum |

## Build order

Added 2026-11-08. Suggested order: the ledger and circuit breaker come first because every other piece depends on them, then the safeguards that protect the budget, then everything else. Start with one app or script, not the full multi-agent system. A phase is finished when its exit check passes and you sign off.

| Phase | Build | Exit check | Status |
| --- | --- | --- | --- |
| 1. Foundation (no trading) | Append-only ledger; budget enforcement and circuit breaker with the per-instrument contract cap; pause switch; full event logging; basic dashboard; security v1 (login, secrets, least-privilege keys) | Tests show the ledger refuses over-budget trades, the pause switch stops everything, and logs are readable enough for a replacement bot to continue | Built: ledger, hash chain, 12-check circuit breaker, pause switch, logging, login-protected dashboard, backups and improvement notes (279 tests pass, 2026-11-21). Remaining: a second backup location, a restore test, a security review |
| 2. Protect the budget | Data health monitor; event blackout guard; risk watchdog; cost tracker | Each one raises a test alert on simulated bad data, an event window, a drawdown breach and an overspend | Partly built: open-loss and Lucid watchdog, alerts with phone push, news blackout for Lucid accounts. Data health monitor and cost tracker not started |
| 3. Paper trading | One market first (futures or crypto futures), one Trader cluster; scorecards with the t-statistic, risk-of-ruin and variant-counter rules; execution analyst. Study areas 1 to 3 run alongside | A minimum sample of logged paper decisions exists, scored per strategy | Partly built: paper broker, baseline trend bot, scorecards (t-statistic, risk of ruin, variant counter), backtests, model review agent. No live data feed or real broker yet; execution analyst not started |
| 4. Prove it | Stress tester; research agent; regime classifier; override scorecard; Meta/Audit Agent; prop-sim mode and the rule-change watcher, both before paying any evaluation fee | Graduation criteria are met and you make the live or no-live call | Partly built: a rule-based audit agent that writes improvement notes. Everything else not started |
| 5. Expand | Stocks cluster; tax helper; filings reader; cash and allocation agent; teach-back mode; options income last | Each addition runs on paper or advisory first, behind the same ledger and caps | Not started |

The Phase 1 design is in the [Ledger and Circuit Breaker Spec](https://claude.ai/artifact/HV6Kx4F2ueEntPWEXLyvK4). Its code files are `ledger_schema.sql`, `ledger_chain.py`, `circuit_breaker.py` and `test_ledger.py`; the spec lists the decisions still open.

The Polymarket students (weather, Bitcoin 5-minute, sports) and any later markets run on their own timelines, but each needs the ledger and its isolated budget before it starts.

## Built so far (2026-11-17)

- **Runner:** one background process that runs the bots, paper broker and watchdog. It always starts paused, writes a heartbeat, and a separate check alerts if the heartbeat stops.
- **Paper broker and baseline bot:** fills, fees and stops written to the ledger. The trend bot is a test of the loop, not an edge.
- **Scorecards and backtests:** per-strategy and per-market stats with a minimum sample, a multiple-testing rule, risk of ruin, walk-forward and placebo tests.
- **Realistic costs (2026-11-19):** optional worse stop fills and bigger slippage in wild bars, plus a stress run under optimistic, base and pessimistic costs. All cost numbers are still placeholders.
- **Holdout test:** the last 20% of the data is kept aside; each strategy gets one look, and every look raises the statistics bar.
- **Spending tracker:** budget, hard stop date and costs on the dashboard, with warnings, an audit note and a gate on adding accounts.
- **Ready to add another account?** A dashboard button and command that report whether eight safety gates pass. It never adds an account, and a pass is not proof of an edge.
- **Dashboard restyle:** dark, phone-friendly, with a LIVE banner whenever a live account exists.
- **Data loader:** reads FirstRate bar files (format assumptions not yet checked on the real sample).
- **Prompt versions:** every LLM instruction text has versions (testing, production, retired). A version goes live only after passing a recorded set of test cases, so a prompt edit cannot quietly change how a bot behaves. Idea taken from Notion's "A New Shape for Work". 223 tests pass.
- **Evaluation pass simulator:** draws fake evaluation attempts from a strategy's own trades and applies daily loss, trailing drawdown, profit target, minimum days, time limit and consistency all at once, and shows which rule costs the most and the expected fees per pass. Checks closed trades only, so results run optimistic. Not yet run on real data. 232 tests pass.
- **Money made view and Account page:** the dashboard Home shows trading results (after fees) for today, the last 7 days, this month and all time, and each account name opens a page with the same by instrument, best and worst. Paper and live are never added together. Deposits, payouts and evaluation fees are not counted.
- **Decisions page:** the dashboard shows every order, approved or refused, with the refusal reasons and what the bot said, plus the times the bots chose not to trade and why. Filter by account and by approved or refused. Read only, Los Angeles time, readable on a phone.
- **Scorecards page:** one card per bot and market with trades so far versus the 30 needed, total result, win rate, average win and loss, biggest drawdown, the t-statistic against the bar it has to beat, and whether it counts as proven. Read only.
- **Improvements page:** notes grouped urgent, attention, info; filter by status and area; Copy for Claude, Done, Dismiss, and write a note, all from one phone-sized page.
- **Menu and account switcher:** every page has links to Home, Decisions, Scorecards and Improvements, plus a dropdown to jump to any account.
- **Your share page:** for prop-firm accounts, what the ledger recorded as paid to you and as evaluation fees, with the net, plus an estimated share of trading profit using a split percentage you type in (assumed 90, not a verified Lucid number).
- **Two-step login:** the dashboard can require the access token plus a 6-digit code from an authenticator app (each code works once; 5 wrong tries lock login for a minute). Turn it on with the totp-new command and a DASH\_TOTP\_SECRET setting. A red banner shows on Home if a live account exists without it. Must be on before any live money. No recovery codes yet.
- **AI provider switch:** the model reviewer picks its AI service by a LLM\_PROVIDER setting (default Anthropic). Another service plugs in by adding one small client class and registering it; each has its own prices, and an unknown or failing provider means the entry is skipped, never approved. No second provider is built yet. 279 tests pass.
- **Model review agent:** the rules originate every entry. The model can only take, shrink or skip one, never create or enlarge an order, and any failure means skip. Placeholder caps: 5 cents per decision and $2 per day. It has to beat the plain bot on scorecards before it counts.
- **Audit agent:** plain rules, no model. It writes improvement notes and never changes code or limits.
- **Dashboard:** login, pause and resume, backups, improvement notes with a Copy for Claude button, scorecards, alerts and research notes.
- **Phone alerts:** ntfy. Urgent alerts include watchdog pauses and a stopped heartbeat.

## Open items and build approach

### Build approach

- **Start with a single app or script**, not the full multi-agent system. An earlier attempt did not go well. Scale to a homelab later.
- **Own core, not TradingAgents** (decision 2026-10-23). TradingAgents (TauricResearch, Apache-2.0, LangGraph) has a decision log, backtesting, Anthropic support and Polymarket odds as an input, but no order execution, ledger or budget caps, pause switch, per-strategy scorecards, or defense against hidden instructions in scraped text. Kept as a reference and a possible later optional stock-research module behind an adapter, scored like any strategy. Worth borrowing: the bull and bear debate and the risk-review step.
- **Keep the current plan** rather than the Grok-edited V2 (decision 2026-10-27). Concerns: a second AI vendor, Composio holding credentials, and added complexity before the ledger exists. Test any such pieces as swappable plugins scored by the scorecard.

### Open items

- Exact stocks sector.
- Paper-trading platform (Webull or NinjaTrader) and their bot and API access.
- Formal security design.
- Book notes versus a retrieval library.
- Per-market live budgets.
- News Agent data source: on hold, no good source yet (not Discord, no images). Discord's coming search indexing of big public servers might help, but we would first need to work out which servers are better than the rest; treat it as untrusted data, scored on paper like any signal.
- Scan-cadence design.
- Final hosting: cloud, Mac mini or homelab.
- A separate "learning bot" idea, not yet scoped.
- Prop firm written confirmations (see the prop firm plan above).

### Left undone (as of 2026-11-17)

- Choose the paper platform and the live data source.
- Load the Lucid 50K Daily rules into the ledger.
- Rotate the exposed Gemini key.
- Test that the ledger survives a Replit restart and redeploy, before relying on the bots.
- Export real historical micro-futures bars for backtests; futures rollover is not handled yet.
- The database only gets new tables when it is brand new; a migration step is needed before the next schema change.
- Fee and slippage numbers are placeholders until the real platform fees are known. The cost stress and holdout tests are reports, not yet gates.
- The FirstRate loader assumes Eastern-time stamps and no header row: check it on the free sample.
- The audit, the account-readiness check and the official calendar are not scheduled yet.
- Write the real test cases for the LLM review prompt (recorded sample proposals and what a good answer looks like). Until they exist nothing can be promoted and the built-in prompt stays in use. Running them calls the model, so the cost goes in the spending plan.
- Rule from the same guide, kept as a standing rule: new bots and agents start as a shadow run (paper), then minimum size on one account, and each step is fixed from real failures, not guessed ones. Not adopted: autonomy by default (trading mistakes are costly, so hard stops and the human-approved pause stay) and a shared-team setup (one person).
- Prop simulation with every rule at once: simulator built 2026-11-21 (eval-sim, all rules together over many attempts); still to run it on real FirstRate history, confirm Lucid's minimum days, time limit and consistency rules, and use it in the go-live review and the account-readiness check (a published test found a strategy that passed each rule alone passed all of them together 0 times in 1,000).
- Discount live expectations: plan for live results at about half of the backtest (one author's rough rule, not proven) and write that into the go-live review.
- Expected worst losing streak and drawdown per strategy, computed before it goes live, so a normal losing streak is not mistaken for a broken bot.
- Outage rule: write down what the bot does when it cannot close a position (broker or exchange down). The watchdog alerts, but there is no written rule yet.
- Replace the placeholder margin, fees, slippage and paper limits (0.5% per trade, 2% daily, 4% drawdown).
- Add a second backup location, a monthly restore test and scheduled backups.
- Decide whether a pause you press by hand may still allow exits.
- Dashboard two-step login; automatic resume after a daily-loss pause.
- Scorecards by market condition (regime classifier) and prediction calibration.
- Read the unfinished book sections and find the missing titles; transcript research on Carver, Clenow, Chan, López de Prado and podcasts.
- Re-read each prop firm's rules monthly and after every payout.

## Why most trading bots fail, and what guards each one

Use this as a checklist before any account goes live. Each reason is paired with what we built against it and what is still missing.

- **No real edge.** The backtest looked good because many variations were tried and the best kept. Guard: minimum 30 trades, required t-stat that rises with the number of variants tried, walk-forward, placebo test, one-look holdout. Still open: this cannot be engineered away; paper trading is how we find out cheaply.
- **Costs eat the edge.** Slippage, fees and gap fills are underestimated. Guard: cost stress test (optimistic, base, pessimistic) and holdout must stay positive under pessimistic costs. Still open: the cost numbers are placeholders until measured.
- **Overfitting.** Tuned to past data, falls apart on new data. Guard: walk-forward, holdout, variant counter.
- **Rules and risk, not strategy.** Prop accounts usually die from a daily-loss or drawdown breach, an oversized position or a bug. Guard: 12-check circuit breaker, prop-firm simulation, hard per-instrument contract cap. Still open: Lucid 50K rules not yet loaded into the ledger.
- **Operations.** The bot goes down, loses its data feed or sends duplicate orders and nobody notices. Guard: heartbeat, watchdog, phone alerts, idempotent orders, backups. Still open: second backup location, monthly restore test, scheduled audit.
- **The owner overrides it.** Turning it off or sizing up after a loss or a win streak. Guard: every override is logged, the pause switch is deliberate, the spending plan has a hard stop date. Still open: override scorecard.
- **Running out of money or patience before it is proven.** Guard: Budget and stop rules, spending tracker, expansion check before adding accounts.

## Ideas from hft.md (checked 2026-11-22)

A directory of 127 TradingView alternatives, read in full. What it claims is unverified. Nothing on it replaces our ledger or circuit breaker.

- **Live price feed:** no free real-time CME futures data exists on the list; free sources are delayed or cover stocks and crypto only. The feed will likely come from the platform Lucid supports, probably with a monthly data fee. The Lucid questions now ask about NinjaTrader, Tradovate, Rithmic and data cost.
- **NinjaTrader free simulator:** futures charts, simulator and backtesting; live data is a 14-day trial, then delayed. A candidate paper platform once Lucid answers.
- **Second opinion on backtests:** run the same trend bot on the same data in QuantConnect LEAN or NautilusTrader and compare with our simulator. Not built.
- **QuantStats:** free drawdown and risk reports to cross-check the Scorecards math. Not built.
- **Skip:** unofficial TradingView tools and scrapers (can break, may breach terms); the Dhan and Hyperliquid MCP servers (they place real orders and would bypass the breaker); AGPL and Commons Clause tools (sharing limits); the TradingView alert tools (OpenAlgo is India-only, OctoBot is crypto-only).
