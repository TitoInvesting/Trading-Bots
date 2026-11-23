---
id: lopezdeprado-afml
title: Advances in Financial Machine Learning (Marcos Lopez de Prado, 2018)
source: PDF of the book supplied by Tito, private research use
status: untested
agents: math, meta, decision, risk, pattern
topics: backtesting, overfitting, cross-validation, labeling, meta-labeling, bet-sizing, sharpe, strategy-risk, leakage
written: 2026-11-15
coverage: chapters 11 (dangers of backtesting), 14 (backtest statistics, partly), 15 (strategy risk, opening), 7 (cross-validation, opening and purging/embargo), 3 (triple-barrier and meta-labeling), 10 (bet sizing, opening) read; chapters 2, 4-6, 8-9, 12-13, 16-22 not read closely
---
# Advances in Financial Machine Learning: concept notes

Status: UNTESTED IDEAS. Nothing here changes code, limits or strategy until paper-trading scorecards support it.
Source: the book as a PDF supplied by Tito (private research use). Own words; no passages or code copied. Not part of the shareable copy.
Coverage: the sections named in the header. This is the most technical book so far; the formulas and code were not checked, so treat every method as a candidate to read properly before building.

## The book in one paragraph
Standard machine learning breaks on financial data because observations overlap in time, signals are weak and history is only one random path. The book proposes fixes: label by what happens first, weight overlapping samples, split data with purging and an embargo, size bets from predicted probabilities, and judge results with statistics adjusted for how many things were tried.

## For the bots
(Advisory background only. Never overrides the hard limits, the circuit breaker or a strategy's written rules.)

What a backtest is for
- A backtest is not an experiment and proves nothing; it is a sanity check on sizing, turnover, cost resilience and scenario behavior. Its job is to throw out bad models, not to tune good ones.
- Do not research with a backtest running in the background: do all the work (data, labels, features, sizing, validation) first, then backtest once. If it fails, start over; do not reuse the failed result to tweak.
- Even a flawless backtest is probably a false discovery if many tests were run on the same data. Record every backtest and trial on a dataset so the winner's Sharpe ratio can be deflated by the number of trials (links to the backtest-overfitting note).
- Common sins: survivorship, look-ahead (check the timestamp of every data point, including release and revision dates), storytelling after the fact, data snooping, optimistic transaction costs, outliers carrying the result, unavailable shorts, unrepresentative periods, ignoring margin or stop-out limits and funding costs.
- Prefer models for a whole class of instruments over one tuned to a single instrument; a finding that works only on one symbol is likely a fluke. Bagging that hurts performance suggests overfitting to a few points.
- Simulate scenarios (many what-if paths) instead of only the one historical path.

Validation (math and meta agents)
- Ordinary shuffled cross-validation leaks because labels overlap in time. Candidate fixes: purge training samples whose label window overlaps the test window, and add an embargo gap after the test window. Walk-forward alone can be overfit because there is a single path; the book proposes combinatorial purged cross-validation to get many paths.
- Embargo idea for live testing: run the strategy on data after its design window and see if results hold, allowing for delays.

Labeling and sizing
- Triple-barrier labeling: label an outcome by which comes first: a profit-take, a stop-loss (both scaled to current volatility) or a time limit. Fits how our trades actually exit.
- Meta-labeling: if a primary rule already decides long or short, train a second model only to decide whether to act and how big. Candidate way to add a filter without letting a model invent the direction.
- Bet size should come from the confidence behind the bet, and should leave reserve when a signal can strengthen. Two strategies with equally right forecasts can make and lose money depending on sizing.
- Count independent bets, not trades; a run of same-side positions is one bet.

Statistics to report (scorecard)
- Beyond return: time range with several regimes, capacity, leverage, largest position relative to average capital, long/short ratio, bet frequency, holding period, turnover, correlation to the market, drawdown and run lengths, implementation shortfall, and return relative to execution costs.
- Probabilistic Sharpe ratio: the chance the true Sharpe beats a benchmark, corrected for short samples, skew and fat tails. Deflated Sharpe ratio: the same but with the bar raised for the number of trials. Candidate checks for the "strategy counts" rule.
- Strategy risk: with symmetric profit and stop sizes, Sharpe depends on precision and the number of bets per year; small changes in hit rate, odds or frequency can make a strategy uneconomic. Test how fragile a strategy is to those inputs.
- Any strategy has an implicit stop-loss (margin call or pain), so model exits explicitly.

## Cautions
- Machine-learning methods need a lot of clean data; futures strategies on one prop account may not have it. Simple rule-based strategies with these validation habits are a more realistic starting point.
- Written for institutions with large data and compute; costs and time may not fit a first build.
- The author is promoting his own methods; formulas not verified here.
- Chapters on feature importance, ensembles, fractional differencing, portfolio allocation and high-performance computing were not read.
