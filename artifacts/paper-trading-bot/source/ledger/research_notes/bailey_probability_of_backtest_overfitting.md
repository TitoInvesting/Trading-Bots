---
id: bailey-pbo
title: The Probability of Backtest Overfitting (Bailey, Borwein, Lopez de Prado, Zhu)
source: public paper (escholarship.org copy), read via a web summary, private research use
status: untested
agents: math, meta, decision
topics: backtesting, overfitting, multiple-testing, validation, scorecard
written: 2026-11-15
coverage: whole paper through a summary of it, not the full text; formulas not checked
---
# Probability of Backtest Overfitting: concept notes

Status: UNTESTED IDEAS. Nothing here changes code, limits or strategy until paper-trading scorecards support it.
Source: the public paper, read through a summary (not word for word). Own words. Not part of the shareable copy.

## The paper in one paragraph
If you try many strategy settings on the same history and keep the best one, the winner often just fit noise. The paper defines overfitting as "the best in-sample setting ranks below the median out-of-sample" and estimates its probability (PBO) with a method that splits history into blocks, trains on half the blocks, tests on the other half, over every combination.

## For the bots
(Advisory background only. Never overrides the hard limits, the circuit breaker or a strategy's written rules.)
- Count every configuration tried for a strategy (the variant counter) and report that number next to any result. Hidden or dropped trials make results look better than they are.
- Judge the selection process, not just the winner: keep the return series of all tried variants so the process can be tested, not only the chosen one.
- Candidate method (CSCV): arrange all variants' returns in time-aligned columns, cut history into an even number of blocks (about 16), form every half-and-half train/test split, pick the best variant in the train half, record its rank in the test half. PBO is the share of splits where it ranks below the median. Candidate threshold from the authors: distrust a backtest above roughly 5%.
- Also report: in-sample vs out-of-sample performance (a negative slope means overfitting), the share of out-of-sample periods with a loss, and whether the chosen variant beats a randomly picked one out of sample.
- A high in-sample Sharpe says little when many variants were searched; high in-sample can come with worse out-of-sample.
- A single hold-out is weak: it may already have been looked at, it is noisy, and short histories waste data (the authors cite about 1,000 observations as a minimum).
- Use enough variants (well above 10) and a history about twice as long as the data used for choosing.
- Do not make PBO the thing a strategy is optimized for; it stops being a good measure.
- The method cannot catch look-ahead data, unrealistic costs, or structural breaks outside the sample; those need separate checks.

## Cautions
- Read through a summary; confirm formulas and thresholds in the paper before coding anything.
- A high PBO can occur when many variants are all similarly good.
- Autocorrelated returns can distort the method.
- Fits our paper-trading scorecard (minimum sample, t-stat, variant counter); consider adding PBO there only after real variants exist.
