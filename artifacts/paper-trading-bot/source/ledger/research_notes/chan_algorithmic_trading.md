---
id: chan-algo-trading
title: Algorithmic Trading: Winning Strategies and Their Rationale (Ernest Chan, 2013)
source: PDF of the book supplied by Tito, private research use
status: untested
agents: math, pattern, regime, risk, decision, meta
topics: backtesting, mean-reversion, momentum, futures, roll-returns, kelly, stop-loss, risk-indicators, stationarity
written: 2026-11-15
coverage: chapter key-points sections for all 8 chapters plus chapter 1 pitfalls list and chapter 8 (leverage) read closely; chapters 2-7 bodies not read through
---
# Algorithmic Trading (Chan, 2013): concept notes

Status: UNTESTED IDEAS. Nothing here changes code, limits or strategy until paper-trading scorecards support it.
Source: the book as a PDF supplied by Tito (private research use). Own words; no passages or code copied. Not part of the shareable copy.
Coverage: the end-of-chapter key points for every chapter, chapter 8's leverage section in full. The statistical test details and strategy walk-throughs in chapters 2-7 were not read.

## The book in one paragraph
Two families of strategies, mean reversion (price returns toward an average) and momentum (price keeps going), each with tests for when they apply, plus backtesting pitfalls and leverage and risk rules. The author says the examples teach technique and are not ready-made strategies.

## For the bots
(Advisory background only. Never overrides the hard limits, the circuit breaker or a strategy's written rules.)

Backtesting and validation
- Use the same program for backtests and live orders to remove look-ahead bias. Walk-forward testing beats a single out-of-sample split; simple models resist data-snooping.
- Checklist before trusting a result: price adjustments (splits, dividends, futures roll gaps), survivorship, short-sale limits, bar data vs tick data for intraday spreads, and whether the test period includes a crisis.
- Significance check idea: simulate many price series with the same length and first moments as the history and see how often chance reaches the strategy's result.

Which strategy fits which market (regime agent)
- Mean reversion: price change is proportional to distance from the average. Candidate tests: ADF, Hurst exponent, variance ratio; half-life of reversion predicts how profitable it can be (a ten-year half-life is useless). Cointegration (CADF, Johansen) finds combinations that revert.
- Futures and currencies are mostly momentum markets; mean reversion appears mainly in calendar spreads, some intermarket spreads, and intraday/seasonal windows.
- Futures returns split into spot return and roll return. Backwardation means positive roll, contango negative. Spot mean reversion does not guarantee futures mean reversion. Roll-return sign tends to persist, which is a main cause of futures momentum.
- Momentum has four causes: roll-return persistence, slow spread of news, forced buying/selling by funds, and high-frequency manipulation. Time-series momentum uses an instrument's own past; cross-sectional ranks instruments against each other.
- Momentum tends to thrive on rare extreme moves; mean reversion is hurt by data errors and spread-based strategies are sensitive to small data errors.
- Candidate intraday ideas: breakouts of a trading range, opening-gap continuation (works for some futures/currencies), momentum after scheduled news, and stop orders clustering near round numbers. Excluded here: high-frequency order-book tricks and stop hunting (Lucid bans HFT and flags micro-scalping).
- Adding a momentum filter to a mean-reversion strategy tends to improve consistency. Scaling into a position (Bollinger-band style) may look worse in backtests but suit live trading.
- Hedge ratios and means can drift; use a moving lookback or a Kalman-style update.

Leverage and risk (risk agent)
- Optimal leverage keeps growth highest; leverage should be held constant as a share of current equity, which means cutting into losses and adding after gains.
- Kelly (mean excess return over variance) is an upper bound only; many strategies' Kelly figure exceeds broker limits or would have ruined the account in the backtest. Prefer half Kelly, or optimize growth on simulated fat-tailed returns, or on historical returns (with data-snooping caution).
- Under a hard leverage cap with several strategies, spreading evenly is not always optimal; the best-growth strategy can deserve most of the capital. Test this on paper before relying on it.
- Constant-proportion portfolio insurance is a candidate way to keep drawdown under a preset ceiling while keeping upside. Relevant to prop trailing-drawdown rules; test in the prop-sim.
- Stops: for mean-reversion, set them so wide they never trigger in the backtest (they exist for rare shocks); for momentum, stops are a natural part of the strategy.
- Risk indicators to test as filters (with data-snooping caution): VIX, TED spread, high-yield bond ETF, carry-trade pairs, negative order flow.
- Forced selling by many similar funds can spread losses (the August 2007 example); crowded positions deserve less size.

## Cautions
- Examples are mostly stocks, ETFs and old data (largely pre-2013), written with MATLAB; futures prop rules and instruments differ.
- Cointegration and stock-pair material is not useful for a futures-only Lucid start.
- Strategy descriptions are illustrations; the author says they may still contain the pitfalls he warns about.
- Everything must be tested on our own paper data with the variant counter and minimum-sample rules.
