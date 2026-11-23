---
id: chan-quant-trading
title: Quantitative Trading (Ernest Chan, 2009)
source: text file of the book supplied by Tito, private research use
status: untested
agents: math, decision, risk, meta, pattern
topics: backtesting, sharpe, kelly, drawdown, overfitting, regime, stop-loss, software-risk, psychology
written: 2026-11-15
coverage: chapter 6 (money and risk) read in full; chapter 3 (backtesting) opening and data section read; other chapters skimmed by heading, not read through
---
# Quantitative Trading (Chan): concept notes

Status: UNTESTED IDEAS. Nothing here changes code, limits or strategy until paper-trading scorecards support it.
Source: text of the book supplied by Tito (private research use). Own words; no passages copied. Not part of the shareable copy.
Coverage: money and risk chapter in full; backtesting chapter partly; the rest only skimmed.

## The book in one paragraph
A practical guide for a small independent trader building an automated strategy business: find a simple, understandable strategy, backtest it honestly, automate execution, and size it with the Kelly formula while expecting fat-tailed surprises, regime shifts and your own psychology to interfere.

## For the bots
(Advisory background only. Never overrides the hard limits, the circuit breaker or a strategy's written rules.)
- Replicate before trusting: a strategy is not understood until it is backtested independently; ideally a second pair of eyes (or a separate code path) reproduces the numbers.
- Kelly sizing: the growth-optimal leverage for one strategy is its mean excess return divided by its return variance; for several correlated strategies it uses the covariance matrix. Maximum growth rate relates to the Sharpe ratio squared over two. Use it as a ceiling, never a target.
- Use half Kelly or less, because estimates are noisy and returns are not Gaussian. Take the smaller of half Kelly and the size that survives the worst historical single-period loss.
- Re-size after every period: shrink after losses, allow growth after gains. A short lookback (about six months for day-scale strategies) makes leverage fall automatically when a strategy decays, which is gentler than shutting it off after one big drawdown.
- Risk always lowers compounded growth: volatility drag (growth is about mean minus half the variance), so a flat random walk loses money over time.
- Four risk types to log separately: market, model (wrong or decayed model, crowding, regime change), software (live trades differ from the backtest), and operational (outage, power, connection). Compare live trades with the backtest's theoretical trades regularly.
- Stops are not a cure-all: in a jump, a stop fills at the gap price. They help in trending/momentum conditions and can hurt when prices mean-revert. A big move on news suggests momentum (exit); a big move with no news suggests a liquidity event that may revert. Treat this as a hypothesis for the regime agent to test per strategy.
- If a position was entered by mistake (bug, data fault), exit at once rather than wait for it to come back.
- Bias list for every backtest: look-ahead, data-snooping (too many parameters tuned; prefer few parameters and out-of-sample testing), survivorship, unadjusted splits/dividends, transaction costs and slippage, and unavailable shorts. Count variants tried.
- Do not rewrite a strategy right after a single big loss; recent experience is overweighted.
- Humans override automated systems most when a position or day is unusually good or bad: log every override (feeds the override scorecard).
- Contagion lesson: when many strategies hold similar positions, forced selling after one fund's loss hits everyone; crowded trades deserve lower size.
- Prefer simple, explainable strategies with a decent Sharpe over complex ones, and measure drawdown depth and duration, not only returns.

## Cautions
- Written in 2009 for equities/ETFs with MATLAB examples; our target is futures on a prop account, where the firm's loss limits cap leverage far below Kelly.
- Kelly with noisy inputs overbets; our code limits stay the ceiling.
- Example returns (SPY, sector ETFs) are old and not predictions.
- Parts not read; do not cite chapters 2, 4, 5, 7 or 8 from this note.
