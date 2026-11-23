---
id: hallsmoore-sat
title: Successful Algorithmic Trading (Michael Halls-Moore, QuantStart)
source: text file of the book supplied by Tito, private research use; the file is labeled 2010 but the author's name is spelled Michael Moore in the filename
status: untested
agents: math, decision, risk, meta, pattern
topics: backtesting, biases, transaction-costs, slippage, kelly, value-at-risk, operational-risk, scientific-method, strategy-ideas
written: 2026-11-16
coverage: chapters 2 (algorithmic trading and scientific method), 3 (backtesting, biases, costs), 5 (own preferences, opening) and 13 (risk and money management) read; chapters 4, 6-12 and 14-16 (software setup, data storage, statistical tests, forecasting, event-driven engine and code, optimization) not read
---
# Successful Algorithmic Trading (Halls-Moore): concept notes

Status: UNTESTED IDEAS. Nothing here changes code, limits or strategy until paper-trading scorecards support it.
Source: the book's text supplied by Tito (private research use). Own words; no passages or code copied. Not part of the shareable copy.
Coverage: the concept chapters named in the header. The later chapters are Python code for a data store, statistical tests and a backtesting engine; they were not read.

## The book in one paragraph
A practical retail guide: use the scientific method to build strategies (hypothesis, null hypothesis, test), backtest while naming every bias, model costs, size with Kelly, measure risk, and plan for operational failure.

## For the bots
(Advisory background only. Never overrides the hard limits, the circuit breaker or a strategy's written rules.)
- Scientific method for strategies: state a question from an observation, a hypothesis, a null hypothesis (for example "no mean reversion; the spread is a random walk"), a testable prediction, then test statistically. When a strategy later stops working, revisit the hypothesis instead of piling on new indicators. This is the opposite of a black-box indicator search and makes decay explainable.
- Treat any backtest as an idealized upper bound on live performance. Four biases: optimization (curve fitting), look-ahead, survivorship, and cognitive.
- Sensitivity check for optimization bias: vary parameters in small steps and look at the performance surface. A smooth surface supports a real effect; a jumpy one suggests an artifact. Fewer parameters and more data help, but old data can belong to a different regime.
- Look-ahead sources: index offsets in code, parameters fitted on the whole data set, and using a period's high or low during that same period (lag them by a period).
- Survivorship: free price data often omits delisted names. Futures are less prone to it.
- Cognitive bias: a 25% backtest drawdown that lasts months is easy to accept on a chart and very hard in live trading. Expect drawdowns of the backtested size and length; stopping a good strategy mid-drawdown is a main reason live results lag backtests. Matters for the "don't override" rule and the override scorecard.
- Backtest the order types actually used: market orders cost slippage, limit orders may not fill. Composite price feeds can show off-exchange outliers in highs and lows; use data from the venue traded. Prefer quoted bid/ask in forex-type markets.
- Transaction costs have three parts: commission and fees, slippage (grows with volatility and latency; momentum strategies suffer more, mean-reversion less), and market impact/spread (small for liquid futures like E-mini index contracts).
- Money management with Kelly: assumptions are Gaussian returns with fixed mean and variance, excess returns after costs, reinvested profits, and uncorrelated strategies; each is shaky. Use rolling estimates and treat Kelly as a ceiling (consistent with the Chan and Carver notes).
- Five risk families to log: strategy/model risk (wrong assumptions, regime change), portfolio risk (factor overload, strategy correlation that can jump in a crisis, volume limits), counterparty risk (broker or exchange default; multiple brokers can mitigate), operational risk (single points of failure, patchy infrastructure, poor record keeping and tax records), and market risk.
- VaR: an estimate of the loss that should not be exceeded at a chosen confidence over a period. Three ways to compute it (variance-covariance, Monte Carlo, historical bootstrap). Weaknesses: says nothing about the size of loss beyond the limit, ignores extreme events, backward-looking, usually assumes normal returns. Use only with other controls.
- Personal side for Tito: know your own tolerance for drawdown and for not interfering; plan ongoing research because few strategies stay hidden; the author suggests larger starting capital than most retail traders use (prop accounts address this).

## Cautions
- Mostly equities and Python examples; its capital, brokerage and data-vendor advice is dated.
- Several statements (for example $50,000 as an ideal minimum) are the author's opinion.
- Statistical test chapters (stationarity, forecasting, machine learning) not read.
- Strategy-idea sources (chapter 5) only opened, not summarized.
