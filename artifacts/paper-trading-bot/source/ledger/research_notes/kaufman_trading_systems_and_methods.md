---
id: kaufman-tsm
title: Trading Systems and Methods, 5th edition (Perry Kaufman, 2013)
source: PDF of the book supplied by Tito, private research use
status: untested
agents: math, pattern, decision, risk, meta, regime
topics: system-testing, overfitting, robustness, trend-following, stops, position-sizing, risk-of-ruin, equity-curve, monitoring
written: 2026-11-15
coverage: chapter 21 (system testing) opening, trend-test conclusions and the full checklist; chapter 23 (risk control) sections on leverage, position sizing, stops, risk of ruin, equity trends and expected vs actual results; chapters 1-20, 22 and 24 not read (about 1,230 pages in all)
---
# Trading Systems and Methods (Kaufman, 5th ed.): concept notes

Status: UNTESTED IDEAS. Nothing here changes code, limits or strategy until paper-trading scorecards support it.
Source: the book as a PDF supplied by Tito (private research use). Own words; no passages or tables copied. Not part of the shareable copy.
Coverage: only the testing and risk chapters. The book is a huge strategy library (trends, momentum, seasonality, cycles, volume, spreads, patterns, day trading, adaptive and multi-time-frame methods) and none of that was read. Treat this note as the testing-and-risk slice, and ask for a second pass on chosen strategy chapters later.

## The book in one paragraph
An encyclopedia of systematic methods plus a long argument that computing power does not replace thinking: define expectations first, test to validate an idea (not to discover one), distrust best-looking results, and then control risk and keep monitoring.

## For the bots
(Advisory background only. Never overrides the hard limits, the circuit breaker or a strategy's written rules.)

Testing discipline (math and meta agents)
- Testing validates an existing idea; it is not for discovery. Write down the premise (a pattern in human behavior or an economic process), the expected number of trades, win rate, and rough profit before testing; then compare. Results that are good for the wrong reason are still an error, so be critical of good results too.
- Choose the success measure in advance (Sharpe or information ratio, drawdown, profit per contract for day trading). A profit-only measure can be carried by one or two huge winners.
- Program every rule: it forces all contingencies to be thought through. Use a platform that cannot look at tomorrow's prices.
- Reserve a large part of the data as out-of-sample; once it has been used the program must not be changed.
- Test only a sensible range of each parameter. Test the main structural parameter (trend length) first; add refinements like stops later, and they should not rescue a losing method.
- Robustness check: the share of parameter combinations that are profitable. High means robust; one lone peak means luck. Candidate acceptance level mentioned: 70% profitable tests.
- A new rule counts only if it improves the average of all tests while the spread stays the same, or lowers the spread with the same average. A rule that fixes one problem is a sign of overfitting.
- Pick final parameters from the middle of a broad good area, not the single best test; profits should be spread evenly over the test period, not concentrated in one good era.
- Check how much profit came from price shocks. A test with no large adverse jumps is unrealistic; one that profited from half the shocks understates risk.
- When two parameter sets earn similar results, prefer the one that spends less time in the market.
- Trade exactly the tested rules on the same kind of data. Continuous back-adjusted futures series are smoother than real contracts and omit roll costs; test and trade on matching data.
- Monitoring never ends: compare live signals and fills with test expectations, reallocate or change order handling as markets change.

Trend-following results from the author's test (illustrative, old data)
- Slow trends tended to beat fast trends; fast trends mostly lost after costs. Some markets trend, some do not (equity index futures were the weakest; interest rates were strong). The market matters more than the exact method.
- A moving-average strategy had many trades and cut losses fast; a breakout method held trades longer with far fewer trades and more risk.

Risk control (risk agent)
- Equal money per instrument is not equal risk; size by volatility (dollar value times annualized volatility, or average true range). Leverage as notional or margin ratio alone is misleading.
- Stops fight price noise: they can fill at the worst price in fast markets. Volatility-based stops (standard-deviation stops) tend to work better than fixed dollar or percent stops, and trailing stops are more practical than initial ones. One bond test showed stops helping on average, but it was a single market and period; verify on ours.
- Risk of ruin: depends on the win rate, the ratio of average win to average loss, and capital in units of risk; more capital or a bigger edge lowers it. For unequal wins and losses there are extended formulas (not checked here).
- Equity-trend problem: growing size with equity means being fully invested at the top, then losing on a larger base; shrinking size during losses means re-entering recovery with less. One answer shown: hold the number of positions steady during a drawdown and re-split total equity between margin and reserve only after the drawdown stabilizes. Compare with the volatility-target approach in the Carver note.
- Is the model broken? Use the binomial probability of the observed number of losses given the expected win rate (e.g., a 33%-win trend system showing ten losers in a row) to judge whether a bad run is within normal variation or a failure. Candidate for the decay alarm.

## Cautions
- Mostly futures and stocks from before 2013; test figures come from old data and a handful of markets.
- Strategy chapters were not read, so do not cite specific methods from them.
- Some formulas (risk of ruin, binomial probability) appeared with text extraction artifacts; verify before coding.
- Kaufman advises against over-optimization but his own long test tables are in-sample illustrations.
