---
id: durenard-pat
title: Professional Automated Trading (Eugene Durenard, Wiley 2013)
source: text file of the book supplied by Tito, private research use
status: untested
agents: math, decision, risk, meta, execution
topics: strategy-swarm, regime-detection, portfolio-aggregation, fault-tolerance, order-management, risk-layers, human-control, monitoring
written: 2026-11-16
coverage: contents; chapters 9 (combining strategies), 10 (analysis of results, parameter search), 11 and 12 (opening: adaptation, fitness feedback), 13 (opening: strategy switching), 21 (fault tolerance), 24-27 (aggregation layer, OMS, human control, risk layer) read; chapters 1-8 (philosophy, strategy basics, market-making), the rest of 12-15 (fitness measures, swarm and learning detail), 16-17 (execution cost and algos), 18-20, 22-23, 28 (code and infrastructure) not read
---
# Professional Automated Trading (Durenard): concept notes

Status: UNTESTED IDEAS. Nothing here changes code, limits or strategy until paper-trading scorecards support it.
Source: the book's text supplied by Tito (private research use). Own words; no passages or code copied. Not part of the shareable copy.
Coverage: see header. Much of the book is Lisp code and FX/ECN infrastructure for a professional desk, so only the design ideas are used.

## The book in one paragraph
Describes a trading business as many small autonomous strategy agents run by a control stack: aggregation of their orders, an order manager, a human control layer and an automatic risk layer. Its main idea is to run strategies in parallel, judge each by its own recent performance, and give risk only to those that are working.

## For the bots
(Advisory background only. Never overrides the hard limits, the circuit breaker or a strategy's written rules.)
- Swarm idea: run many fixed-rule strategies at once in paper mode, score each continuously, and let only the currently well-performing ones trade. Like a chief investment officer who cuts a trader's risk until the trader works again instead of firing them. Fits our paper-first design: paper scorecards decide who gets live size.
- Regime without guessing: instead of a subjective call ("the market is trending"), read the regime from how a trend strategy and a mean-reversion strategy are performing. Complementary strategies tend to be good and bad at different times, so switching by recent performance beat simply summing them in the author's tests (his claim, not verified by us).
- Switching has costs: moving between strategies costs slippage and fees, and strategies of the same type tend to win and lose together, so switching within a regime adds little.
- Aggregate positions across strategies on the same contract: if one wants to buy and another to sell, send only the net order (saves the spread) and credit each strategy its own share with a book transfer. Then give each strategy its fill so it can keep deciding; allocate partial fills in proportion. Keep per-strategy records even though the broker only sees the net. Important for several Lucid accounts and several bots on the same market: the ledger needs per-bot and per-account views. Hedging rule warning: netting inside one account is fine; opposing positions across accounts are exactly what Lucid bans.
- Portfolio of models: classical mean-variance allocation needs stable expected returns and correlations, which markets do not give, and the author says to use it only where statistics are stable. He prefers combining strategies from their trade statistics: average win, average loss, win probability, time in trade, time flat. Strategy types differ: acceleration models sit flat longest, trend followers next, mean reversion is almost always in a trade.
- Per-trade statistics to log for every bot: percent profitable, win/loss ratio, average log return, total, positive and negative P&L, profit factor, average duration, kept as a rolling series (not just a final number) so fitness can be tracked over time.
- Parameter search: plot results against the parameter; for two parameters use a heat map. Look at the shape, not the top cell (matches the Bailey and Halls-Moore notes).
- Adaptation, three types: swarm (fixed agents, pick the performers), smart (one agent learns), scary (swarm of learners). Start with swarm only.
- Fault handling (chapter 21): after a disconnect, restart offline, rebuild state by replaying missed prices and fills in order, and go live only when caught up; compare the system's positions and orders to the broker's and fix differences. Record the system's own view of positions and orders to disk continuously. This is the reconciliation check the ledger should run on every restart.
- Busted or reversed trades: the exchange can cancel a trade, leaving a one-legged position. Keep a separate error ledger for P&L that was not real; account for it in the risk layer without rewriting the bots' states.
- Quote filters: ignore a price outside a band around recent history, a spread wider than normal for that time of day, or a timestamp too old for the feed's usual latency. Remove stale quotes.
- Logs: write them so scripts can parse them, one event per line, so a failure can be replayed. "A jam of logs is better than a logjam of errors." Knight Capital's 2012 loss is the cited bug example.
- Motto: "when in doubt, get out." If computing or network trouble appears, reduce exposure first and diagnose after.
- Order manager as a controller: its job is to make the real position match the desired one. Block new market events while an order cycle is in progress so state stays consistent. A bot should always know what to do from any state (a finite-state design), including after finding itself in an unexpected position.
- Human control: a dashboard to set parameters and position limits; a scheduler that flattens or blocks new entries before weekends, holidays and big news (do not open a trade whose average length exceeds the time left before the event); a monitor for exposure, P&L and equity curves; a panic button. Humans may only reduce risk through the risk dial, never increase it. Matches our Tito-only controls.
- Six risks the author lists: market risk per strategy (stops), model risk (regime), correlation shocks, disconnects (keep a second data source and a backup way to trade), bottlenecks (throttle updates), and race conditions/bugs (alarm on too many orders per period or size breaches; ask the broker for its own limits).
- Portfolio risk manager: compute total P&L live; when it drops, cut the strategies that are losing first and keep the winners, and flatten everything if total P&L hits a stop. Hard to match with Lucid's trailing drawdown unless the cut starts well before the account limit.

## Cautions
- Written for a professional FX/futures desk with ECN access, Lisp code and a lot of infrastructure; much does not apply to prop-account micro trading.
- The swarm results are the author's own tests with no outside check. Switching by recent performance can chase noise; require a minimum track record and a cooldown before any bot gains or loses size.
- Fitness measures (the book's RTNAV and related), swarm mechanics and the learning chapters were not read, so those ideas are only described at the top level.
- Part Three on execution costs and algos not read.
