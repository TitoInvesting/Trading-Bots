---
id: kumiega-qmm
title: Quality Money Management (Andrew Kumiega and Benjamin Van Vliet, 2008)
source: text file of the book supplied by Tito, private research use
status: untested
agents: meta, risk, math, decision
topics: development-process, stage-gates, shadow-trading, probationary-trading, statistical-process-control, root-cause, failure-analysis, regression-testing
written: 2026-11-16
coverage: contents and preface, ch.1 opening (quality history), ch.3 (four-stage method), ch.6 (money document, opening), ch.12 (gate 1), ch.17 (shadow trade, regression tests), ch.23 (probationary trading), ch.28 (SPC control charts, opening) and ch.29 (failure analysis, root causes) read; chapters 4-5, 7-11, 13-16, 18-22, 24-27 and 30 not read or only skimmed by heading
---
# Quality Money Management (Kumiega and Van Vliet): concept notes

Status: UNTESTED IDEAS. Nothing here changes code, limits or strategy until paper-trading scorecards support it.
Source: the book's text supplied by Tito (private research use). Own words; no passages copied. Not part of the shareable copy.
Coverage: see header. It is a process-engineering book (manufacturing quality methods applied to trading), light on formulas and code.

## The book in one paragraph
Treats a trading system as a manufactured product: write it up before building, move it through four stages (design, backtest, implement, manage) with a review gate between each, and once live monitor it like a production line with control charts, so you notice when the process has changed rather than guessing.

## For the bots
(Advisory background only. Never overrides the hard limits, the circuit breaker or a strategy's written rules.)
- Four stages with gates: (1) design and document the idea, research the method, prototype, check performance; Gate 1; (2) backtest with cleaned data, in-sample and out-of-sample tests, shadow trading; Gate 2; (3) implement, test against the prototype, probationary trading; Gate 3; (4) manage portfolio and risk with performance controls; then repeat the cycle for improvement. Maps to our paper-first path: a bot's stage and gate status should be a field in the ledger, and no live size before its gate is passed and recorded.
- Write the idea down before any testing: what it trades, time horizon, capital needed, preliminary research, and expected edge versus alternatives. Acceptance criteria are written before the backtest so a result cannot move the goalposts.
- Gate questions worth copying: is it fully defined, are the documents delivered, is it technically feasible, does it have an edge, is there a plan for the next stage. Gates are held about monthly and may stop a project so resources go elsewhere. Our version: a monthly review where each bot is promoted, held or retired, with the reason logged.
- Regression test suite: keep the verified results from the first prototype test as a gold standard. After data cleaning, code changes or refactoring, rerun and compare; a difference means something broke. On a small sample (the book's example is 20 stocks) the prototype and the full-universe pipeline should agree before scaling up. Useful for our tests: store a fixed set of historical bars and expected trades for each bot.
- Benchmark against the achievable, not an index that contains things you cannot trade; also compare against a perfect-foresight upper bound to see how much room is left.
- Shadow trading and probationary trading: run the system on live data with simulated or tiny orders before it gets full capital. Probation finds remaining design and software flaws and shows what tools the operator needs. Live results should look like the final product's before full size. Matches our paper phase and the Lucid evaluation.
- Statistical process control (SPC): a strategy's results are random, so the question is whether the pattern is normal variation or the process has changed. Set control limits from the backtest (mean and spread of per-trade or per-period results); live results outside the limits mean "something changed, investigate", not "predict the future". Two chart kinds: variable charts (numbers like profit per trade) and attribute charts (win or loss counts, good for trigger systems). Pairs with Kaufman's binomial "is the model broken" check.
- Compare live to backtest with a plain statistical test (t-test or analysis of variance) on win rate, average win and similar. If the live distribution differs, check inputs first (rule change, data, regime) before blaming the model.
- Failure analysis: failure mode and effects analysis (list how the system could fail, rank by severity, frequency and difficulty of detection, record the mitigation); five whys for root cause; fishbone and Pareto charts to see which causes matter most. For the ledger: every circuit breaker trip or large loss gets a short root-cause entry.
- Parallel replacements: keep new strategies in development so there is one ready when an old one stops working (the book's example: a top fund that had to stop taking money in 2004 as its edge faded).
- Single-metric focus is not enough: also monitor attribution (which part earned the money) and risk measures with control charts.

## Cautions
- It is a generic process book from the manufacturing quality world; some of it (cross-functional teams, product committees, buy versus build) assumes a firm, not one person plus bots.
- Control limits assume roughly stable, independent results; trading results are often fat-tailed and autocorrelated, so limits need checking and will give false alarms.
- Formulas for control limits, the performance and risk chapters (26-27) and the technology chapters (19-22) were not read in detail.
- Sample figures and market claims are from 2008 and unchecked.
