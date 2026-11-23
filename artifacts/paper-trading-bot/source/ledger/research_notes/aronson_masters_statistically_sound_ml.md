---
id: aronson-tssb
title: Statistically Sound Machine Learning for Algorithmic Trading of Financial Instruments (Aronson and Masters, 2013)
source: PDF of the book supplied by Tito, private research use
status: untested
agents: math, meta, decision
topics: walkforward, cross-validation, overlap, selection-bias, significance-tests, permutation-test, bootstrap, thresholds, filtering
written: 2026-11-15
coverage: the introduction (testing methods, overlap, performance criteria) and the bootstrap and Monte-Carlo permutation sections read; the rest is a manual for the TSSB software (commands, indicator lists) and was not read
---
# Aronson and Masters, TSSB book: concept notes

Status: UNTESTED IDEAS. Nothing here changes code, limits or strategy until paper-trading scorecards support it.
Source: the book as a PDF supplied by Tito (private research use). Own words; no passages or code copied. Not part of the shareable copy.
Coverage: concepts from the introduction and the significance-test sections. Most of the 540 pages is a user manual for the free TSSB program, which we do not plan to use. The authors are David Aronson and Timothy Masters.

## The book in one paragraph
A tutorial for a program that builds trading systems from predictive models: compute indicators (look backward) and targets (look forward), train a model, turn predictions into trades with thresholds, and test honestly. The useful part for us is how it separates real skill from luck.

## For the bots
(Advisory background only. Never overrides the hard limits, the circuit breaker or a strategy's written rules.)
- Two uses for a model: run a whole strategy, or filter and size the trades of an existing rule-based system. Filtering is the lower-risk first use (links to meta-labeling in the López de Prado note).
- Indicators use only the past; targets use only the future. Keep them strictly separate in code and logs.
- Threshold tradeoff: a threshold near zero gives many mediocre trades, a far threshold gives few accurate ones. Choose it with a minimum trade count so it is not tuned on a handful of trades. Larger predictions tend to be more reliable.
- Never let any data used for training also be used for testing. Walkforward (train on a long past block, test on the next short block, roll forward, pool all test trades) mimics live trading and shows robustness: compare short and long test blocks; if results fall as the block lengthens the market is changing faster than the model can follow, so retrain often.
- Cross-validation uses all data for testing but trains on future data, is more sensitive to regime change, and is hurt by overlap. Prefer walkforward for our scorecards.
- Overlap: when a target looks ten bars ahead, neighboring cases share most of their outcomes, so the effective sample is far smaller than the row count. Count independent outcomes.
- Judge by financial results (profit factor, return relative to drawdown), not model accuracy; a profitable system can be driven by a model with a poor R-squared because only extreme predictions are traded.
- Prefer performance measures that hold up out of sample: profit factor and statistics built from many trades generalize better; statistics depending on the order of gains and losses (drawdown) generalize poorly, so do not optimize on drawdown.
- If the in-sample target average differs a lot from the out-of-sample average on a fold, that fold's poor result may be market drift, not model failure; log both.
- Significance: compute the probability (p-value) that a worthless system would do as well by luck. Two candidate tests: bootstrap on the mean trade return (needs enough trials, checks that two bootstrap variants agree, and is fragile with highly skewed returns; block versions handle serial correlation) and Monte-Carlo permutation test (works for any statistic, ignores skew, but has no version for serial correlation and is less proven).
- Selection bias: picking the best indicators or settings from many candidates inflates results; run the permutation test over the whole selection procedure to get an honest p-value. Maps to our variant counter and the overfitting note.

## Cautions
- The program-specific parts (commands, indicator library) are not relevant to our build.
- Written in 2013; machine-learning ideas assume lots of data per instrument.
- The authors note the permutation test is relatively new and not rigorously proven.
- I did not read the model chapters (committees, boosting, stepwise selection), so do not cite them.
