---
id: carver-systematic
title: Systematic Trading (Robert Carver, 2015)
source: PDF of the book supplied by Tito, private research use
status: untested
agents: math, decision, risk, pattern, meta
topics: position-sizing, volatility-targeting, forecasts, diversification, costs, instruments, futures, kelly
written: 2026-11-15
coverage: the summary boxes at the end of the instrument, forecasts, combining, volatility targeting, position sizing, portfolio and costs chapters, plus the volatility-target section; theory, trading-rule details and the practice examples not read
---
# Systematic Trading (Carver): concept notes

Status: UNTESTED IDEAS. Nothing here changes code, limits or strategy until paper-trading scorecards support it.
Source: the book as a PDF supplied by Tito (private research use). Own words; no passages copied. Not part of the shareable copy.
Coverage: the framework chapters' summaries and the volatility-target section. Part One (theory) and Part Four (worked examples) were not read, and I did not check any table values beyond those quoted below.

## The book in one paragraph
A step-by-step framework for running a trading system as a pipeline: choose instruments, turn each trading rule into a "forecast" number, combine forecasts, fix a risk budget with a volatility target, convert that into position sizes, spread across instruments, and tailor the speed to costs. Its core idea is that risk is controlled by sizing, not by predicting.

## For the bots
(Advisory background only. Never overrides the hard limits, the circuit breaker or a strategy's written rules.)

Pipeline the math/decision agents can follow
- Forecast: every rule outputs a signed number; positive means long, negative short, zero no position. Scale so the average absolute value is about 10 and cap at plus or minus 20 (the cap stops one rule from dominating).
- Combine rule variations with positive weights that sum to 100%, then multiply by a diversification multiplier (at least 1.0, capped at 2.5) so the combined forecast keeps the same typical size; cap again at plus or minus 20.
- Volatility target: set a fixed percentage-of-capital annual risk target; cash target = capital times that percentage; daily cash target = annual divided by 16 (square root of about 256 days).
- Do not change the percentage target after the fact (no raising it when confident, no lowering it when nervous); the only acceptable change is a one-time cut if the loss tolerance was misjudged. Start with less capital and build up.
- Re-base on current capital every day: after losses the cash target shrinks, after gains it grows back (the Kelly logic). This is automatic risk reduction.
- Position size per instrument = forecast times volatility scalar divided by 10, where the scalar is the daily cash target divided by the instrument's daily value volatility. Higher-volatility instruments get smaller positions, so each trades at equal risk.
- Spread over instruments with weights that sum to 100% (candidate method: handcrafted or bootstrapped weights from after-cost subsystem returns; rule of thumb is to scale correlations by 0.7 for dynamic strategies; floor negative correlations at zero). Cap the instrument diversification multiplier at 2.5. Round to whole contracts.
- Position inertia: do not trade if the current position is within about 10% of target; it cuts costs a lot. Do not use it (or use less) for fast strategies.
- Volatility targets are capped: with half Kelly the book's tables put most people at or below 12-25% depending on Sharpe and skew, and nobody above 50%. These are ceilings; prop-firm loss limits are far tighter and win.

Choosing instruments
- Need enough history and price data, volatility not extremely low (it forces huge leverage), reasonable correlation mix, low cost, good liquidity, exchange-traded preferred, and an understanding of what drives the price.
- Strong negative skew needs care. Hold the largest diversified portfolio the account can handle given minimum contract sizes.

Costs and speed
- Standardized cost: round-trip cost expressed as a Sharpe ratio drag (twice the cost of one block divided by annualized value volatility). Cost of a rule = turnover per year times that.
- Speed limit candidate: keep trading cost for an instrument under about one third of a conservative pre-cost Sharpe (0.40 for systematic, 0.25 for discretionary), meaning about 0.13 or 0.08 Sharpe per year. Slow the rule down or drop the instrument if over.
- Use after-cost returns for weights and tests.

For the scorecard and learning loop
- Number of independent bets matters: the diversification multiplier doubles as a measure of it.
- Back-test weights on a rolling out-of-sample basis and report after-cost results.

## Cautions
- Written for a personal-capital system with leverage and a small number of positions; prop accounts add their own limits (our code sits on top).
- Table figures (12-25% targets, 2.5 cap, 0.13 speed limit) are author recommendations, not verified here.
- A volatility-target scheme sizes by recent volatility, so a sudden jump in volatility can still hurt.
- Cross-check any formula against the book before coding it; summaries here are conceptual.
