---
id: narang-black-box
title: Inside the Black Box (Rishi Narang, Wiley 2009)
source: OCR text of the book supplied by Tito, private research use; OCR is noisy
status: untested
agents: math, decision, risk, meta, pattern
topics: research-process, in-sample, model-risk, regime-change, monitoring, transaction-costs, risk-models, alpha-models
written: 2026-11-16
coverage: research chapter (scientific method, in-sample training), risk-inherent-to-quant chapter and its monitoring tools, risk-models opening, transaction-cost-model types, alpha-model trend vs mean-reversion framing; portfolio construction, execution, data, criticisms and evaluating-a-quant chapters not read
---
# Inside the Black Box (Narang): concept notes

Status: UNTESTED IDEAS. Nothing here changes code, limits or strategy until paper-trading scorecards support it.
Source: the book's text supplied by Tito (private research use). Own words; no passages copied. Not part of the shareable copy.
Coverage: see header. The scan has OCR errors; ideas were read through them, but details could be off.

## The book in one paragraph
A non-math tour of how a quant system is built from parts: alpha model (the forecast), risk model, transaction cost model, portfolio construction, execution, data and research. Written for people evaluating quant funds, so it is strong on what can go wrong.

## For the bots
(Advisory background only. Never overrides the hard limits, the circuit breaker or a strategy's written rules.)
- Research loop: observe, theorize, deduce a testable prediction, then try to falsify it. Markets change, so research never ends; a strategy needs a scheduled re-test, not a one-time approval.
- Idea sources: watching markets, academic papers, ideas migrated from other markets, and discretionary traders' habits. Each idea still needs a written reason it should work.
- In-sample training means choosing parameters that did best on past data. In-sample results are the answer key to the test: they show only that the model can explain the past. Only out-of-sample results count as evidence. Matches the Bailey, Aronson and López de Prado notes.
- Model risk, three kinds: inapplicable (the model's assumptions do not fit the market now), misspecified (wrong form), and implementation errors. Example: after a server restart the execution engine kept trading while the alpha model was offline and sold most of the portfolio. Lesson for the ledger: execution must never act on stale or missing signals; a missing forecast means flat or hold, not "continue".
- Other risks: regime change (relationships that held stop holding), exogenous shocks, and contagion (many traders in the same trade exit together).
- Monitor live behavior: P&L pattern versus expectation, hit rate, losers held longer than usual, slippage versus modeled slippage, and system health (latency, missed data, restarts). Any drift is a flag to the risk and meta agents, not an automatic change.
- Eliminate unintended exposures: if the idea is "A beats B", hold both sides so market direction does not decide the result. For a single-direction futures bot, log what unintended exposure each trade carries (for example overall equity direction across ES, NQ, RTY) so correlated trades are not counted as separate bets.
- Transaction cost models come in four types: flat (same cost per trade), linear, piecewise-linear and quadratic (cost grows faster as size grows). Costs depend on volatility, trend direction and liquidity. For micro-sized prop accounts a flat-plus-slippage model is enough; build the cost model from our own logged fills.
- Trend following (follow price moves) versus mean reversion (bet on a return to normal): the first loses small and often and wins on big moves; the second wins often and can lose big when a relationship breaks. Size and stops should differ by type.

## Cautions
- Written for hedge-fund allocators in 2009; mostly equities and large portfolios. Portfolio-construction and execution chapters (sizing methods, order handling) were not read.
- Data and evaluating-a-quant chapters not read; may contain a useful due-diligence checklist.
- OCR noise: numbers and names may be wrong.
