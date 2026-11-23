---
id: hilpisch-pff
title: Python for Finance (Yves Hilpisch, O'Reilly 2014)
source: OCR text of the book supplied by Tito, private research use
status: untested
agents: math, risk, pattern, meta
topics: vectorized-backtest, regimes, volatility, value-at-risk, monte-carlo, portfolio-theory, sharpe, implementation-bugs
written: 2026-11-16
coverage: contents; ch.3 technical-analysis example (trend regime backtest); ch.6 (log returns, rolling volatility, stylized facts, opening); ch.10 risk-measures section (VaR, credit VaR, Monte Carlo assumptions); ch.11 portfolio theory opening (Sharpe, random portfolios, efficient frontier); all other chapters (language basics, data types, plotting, I/O, performance, math tools, Excel, object orientation, web apps, option pricing code) not read
---
# Python for Finance (Hilpisch): concept notes

Status: UNTESTED IDEAS. Nothing here changes code, limits or strategy until paper-trading scorecards support it.
Source: the book's text supplied by Tito (private research use). Own words; no code or passages copied. Not part of the shareable copy.
Coverage: see header. It is mainly a Python tutorial built around option pricing and simulation; 2014-era Python 2 and old pandas calls, so the code is outdated. Only the finance ideas were used.

## The book in one paragraph
Teaches Python for quantitative finance through worked examples: implied volatility, Monte Carlo simulation of prices, time-series handling, risk measures and portfolio optimization, and a simple trend backtest. Not a source of trading edge; useful for how to compute things.

## For the bots
(Advisory background only. Never overrides the hard limits, the circuit breaker or a strategy's written rules.)
- Vectorized trend-regime backtest (the book's example, on the S&P 500 index): compute a short and a long moving average (42 and 252 days); define a regime of +1 (long) when the short average is more than a threshold above the long, -1 (short) when more than the threshold below, 0 (cash) otherwise; strategy return = yesterday's regime times today's market return. The shift by one day is the key look-ahead guard: the position is decided before the return it earns. Good default pattern for a bot's backtest and a unit test (a test should fail if the shift is removed).
- The author's own result: the strategy beat the market mostly by shorting during the 2003 and 2008-09 declines, ignoring transaction costs and operational issues. He says so himself. Do not treat as evidence; costs, slippage, and walk-forward testing are required (see Colby, Halls-Moore, Aronson notes).
- Log returns (log of price over previous price) are additive over time, so cumulative return is the exponential of their sum. Use log returns inside the math agent and convert for display.
- Stylized facts of returns, shown on index data: volatility clusters (calm and wild periods persist) and the leverage effect (volatility tends to rise when prices fall and fall when they rise). Practical use: size and stops should react to recent volatility; a rolling volatility (standard deviation of log returns, scaled by the square root of trading days, 252 a year) is the simple estimator. Matches the Carver volatility-target note.
- Value-at-risk (VaR): a loss figure not exceeded with a chosen probability over a period. Example logic: simulate many price outcomes for the period, sort the profit and loss, and read the loss at the chosen percentile. It says nothing about how bad the loss is beyond that point and depends on the assumed model (the book's example assumes a smooth bell-shaped model with constant volatility, which understates crashes; a jump model gives fatter tails). Use only with other controls; our hard dollar limits matter more.
- Monte Carlo variance warning: results from random simulation vary with the number of draws and the random seed; use many draws, fixed seeds for reproducibility, and variance-reduction tricks (the book covers antithetic draws and moment matching). For bots: log the seed with every simulation so a result can be reproduced.
- Credit-risk version of the same idea (probability of default times loss level) is for counterparties; broker or prop firm failure is our analogue and is already a risk-family item.
- Portfolio theory in code: random weights give a cloud of return/volatility points; the best ones for a given risk form the efficient frontier; Sharpe ratio is excess return over a risk-free rate divided by standard deviation. Maximizing Sharpe gave the author's example a ratio of about 1.06. Caveats from our other notes: expected returns and correlations are unstable, so optimized weights are fragile; equal or inverse-volatility weights are a safer default.
- Principal component analysis (shown in chapter 11) can show that a few factors explain most movement across assets (the example says about 95% from a few components). For us it suggests checking how many independent bets the bots really hold across ES, NQ, RTY and metals.
- Implementation notes: pandas vectorization is much faster than loops and less error-prone; performance chapters cover compiled speedups. For our scale (a few micro contracts, minute or daily bars) speed is not a concern; correctness is.

## Cautions
- Examples use stock indexes, options and a European volatility index; none of it is futures-prop-account specific.
- Code is Python 2-era with deprecated pandas functions (rolling_mean and similar); rewrite rather than copy.
- Option pricing, stochastic-volatility and jump models were not read in depth; irrelevant until options are in scope.
- Chapters on language, I/O, plotting, Excel, object orientation and the web app not read.
