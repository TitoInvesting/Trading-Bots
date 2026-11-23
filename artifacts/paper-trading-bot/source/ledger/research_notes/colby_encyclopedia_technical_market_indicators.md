---
id: colby-encyclopedia
title: The Encyclopedia of Technical Market Indicators (Robert W. Colby)
source: text file of the book supplied by Tito, private research use
status: untested
agents: pattern, math, decision, meta
topics: indicators, walk-forward-testing, indicator-errors, curve-fitting, combining-indicators, volatility, breakouts, seasonality
written: 2026-11-16
coverage: contents (about 100+ indicator entries listed), Part I chapters 2 to 4 (walk-forward method, common errors, others' advice), and the entries for Average True Range, Black-Box Systems, Data Exploration, Hypothesis Testing, Combining Multiple Indicators, Donchian rule, Elder/Colby indicator seasons, and the Days-of-the-Month table opening; second pass added Bollinger Bands, Directional Movement (DMI/ADX), Keltner Channel with EMA filter, MACD and Market Profile; CCI, Chande, KST, Coppock, Aroon and the other roughly 140 entries, mostly stock-market breadth/sentiment/options data, not read
---
# Encyclopedia of Technical Market Indicators (Colby): concept notes

Status: UNTESTED IDEAS. Nothing here changes code, limits or strategy until paper-trading scorecards support it.
Source: the book's text supplied by Tito (private research use). Own words; no passages or tables copied. Not part of the shareable copy.
Coverage: see header. Mostly a stock-index reference (1980s-2000s); the author's own test results are his claims and are not verified.

## The book in one paragraph
A reference book of more than a hundred indicators (trend, momentum, sentiment, breadth, seasonality), preceded by a short methods section that argues every indicator should be tested walk-forward before it is trusted.

## For the bots
(Advisory background only. Never overrides the hard limits, the circuit breaker or a strategy's written rules.)
- Walk-forward test in nine steps: write a logical hypothesis; get lots of data; check it for outliers and against a second source; split into time segments with the first one longest; optimize the parameter on the first segment only; test that parameter on the next unseen segment and record only that result; add the segment to the seen data; repeat until the data is used up; judge the indicator only on the unseen results. If it passes, run a final optimization on all data for live use. Matches the Aronson and López de Prado notes; the quant agent can use it as its standard backtest recipe.
- Six errors to avoid in indicator design:
  1. Double signals from a moving window: an indicator can signal once when a big value enters the window and again when it drops out (momentum, rate of change, fast simple averages). The drop-out signal carries no new market information.
  2. Structural change: data meaning shifts over time (more issues, new instruments), so raw levels are not comparable; use ratios or deviation from a trailing average.
  3. Use percentages, not points or dollars, when comparing across years (momentum in points is not comparable after a large price move).
  4. Too much complexity and curve fitting; a model you cannot understand will not be followed in a bad stretch.
  5. Learning from live trading alone is slow and costly; simulate experience through tests.
  6. "Trader's hell": rules with gaps. Every state needs a defined action.
- Black-box indicators (formula not disclosed) are avoided: you cannot know when their assumptions have broken, and you will drop them after a few losses. Same position as our "notes are data, bots follow written rules" design: a signal source the system cannot explain should not drive money.
- Combining indicators: the number of combinations explodes (ten indicators give billions of combinations once you count all subsets and weights), complex combinations become uninterpretable, and a chain is as weak as its weakest link. Weighting suggestion from a quoted trader (Eckhardt): weight each indicator 1 or 0 (use it fully or not at all) rather than optimizing weights. Alternative (Merrill): weight by past forecast accuracy at several horizons. Track each component indicator separately so a change in its behavior is visible. Fits the decision agent's confluence idea; keep votes equal and logged.
- Research phases from a quoted practitioner (Earle): formulate the problem, collect data, develop precise decision rules, test them on predictions, set controls for live use, then implement. Controls named in advance: close positions at a preset percent loss and suspend a rule after a preset number of consecutive losing trades until revised. Supports the existing circuit-breaker design (suspension is a prewritten rule, not a judgment call).
- Simplicity (quoted from Pelletier): each added parameter reduces reliability on unseen data. Another quoted view (Krutsinger): the system must fit the trader's temperament and be simple enough to follow.
- Aronson "cells" method is listed (evaluating an indicator by classifying outcomes into cells); only its title was seen here, see the Aronson note.
- Average True Range: the true range of a bar is the largest of (high minus low), (high minus previous close) and (previous close minus low), so overnight gaps count; ATR is its smoothed average (Wilder used a smoothing constant of 1/14). Useful for volatility-based stop distance and position size (see Carver note).
- Donchian rule: buy when price breaks above the highest high of the last four weeks, sell when it breaks below the lowest low. A basic channel breakout; a candidate for the trend-following baseline strategy with a parameter-sensitivity check.
- Indicator seasons (Elder's idea on MACD histogram, with the author's daily-data variant said to beat the market without optimization): the long/short rule depends on whether the histogram is above or below zero and whether its slope is rising. Treat as an untested candidate only; the author reports Elder's original did not hold up in his tests.
- Seasonality (days of the month, months, holidays): the book tabulates win rates by calendar day. Treat as hypotheses for the pattern agent; calendar effects are easy to data-mine and need walk-forward and multiple-testing correction (see Bailey and López de Prado notes).

## Second pass: indicator entries (untested candidates for the pattern agent)
- Bollinger Bands: a simple moving average (20 bars is the default) with bands two standard deviations above and below; Bollinger suggests 10 bars with 1.5 deviations for short term and 50 with 2.5 for long term. He does not treat a band touch as a signal by itself: a touch of the upper band with a confirming independent indicator means continuation; a touch with the other indicator disagreeing, or a final high that fails to reach the band, signals weakness. Use as context for price versus normal range, combined with an independent indicator.
- Author's mechanical test of Bollinger as a buy-low/sell-high rule on S&P futures (long only, close below the 10-bar average minus 2 deviations, exit above plus 2): mostly winning trades but about a third less profit than buy-and-hold, no costs counted, no protection in crashes, shorting lost money. Lesson for us: a high win rate with fat-tail losses; a mean-reversion bot needs a hard stop and size cap (see Chan and Narang notes).
- Directional Movement (Wilder): from each bar compute the part of the range that lies outside the previous bar's range, up and down, divide each smoothed value by smoothed true range to get plus and minus direction lines, then ADX is the smoothed gap between them. Wilder's claim that markets trend only about 30% of the time makes ADX a trend filter: below about 20 trendless, above about 25 trending. Candidate regime input for the pattern and decision agents (when ADX is low, switch off trend entries and allow mean-reversion). Smoothing constant 1/14.
- Keltner channel with trend filter: a short exponential average (4 bars) plus and minus a multiple (77%) of ATR; buy when the close falls below the lower band while above a long exponential average (274 bars), exit above the upper band or when the close drops below the long average; mirror for shorts. The author's test on S&P futures: 74% winning trades, about one trade a month, total profit about 20% under buy-and-hold, shorts profitable, drawdowns moderate, no costs. The parameters (4, 77%, 274) look heavily optimized; treat the shape (short-term fade inside a long-term trend filter) as the idea, not the numbers, and apply the walk-forward and sensitivity tests.
- MACD (Appel): fast average minus slow average (12 and 26 by default), a signal line (9-bar average of that), and a histogram (the gap between them). Appel's own rules were sold separately; the book's mechanical monthly test (cross of MACD over its signal line, long only) matched buy-and-hold with about 58% winning trades and one trade roughly every 2.5 years. Weak evidence as a standalone rule; useful as a trend/momentum input. Elder's histogram idea and Colby's daily variant are in the first pass.
- Market Profile: counts trades at each price during a session to show where value was accepted; prices that leave value and return tend to find support or resistance there. Needs tick data and volume at price; skip until the data feed supports it.
- All of these are simple price-based formulas; the author's stats were on index data with no costs, so none is evidence of an edge. Use them as the candidate pool for walk-forward tests on micro futures, with cost and slippage included.

## Cautions
- Most entries concern stock breadth, sentiment, options and fund-flow data that our futures bots will not have; the cyclic, astrology and Gann entries are weak evidence and were not studied.
- The author argues technical analysis has been "tested by real money for decades"; that is an assertion, not evidence of edge after costs.
- Test results are on index data, mostly pre-2003, no costs modeled in the tables seen.
- About 150 entries unread: Bollinger, MACD, Keltner, ADX/DMI, CCI, Chande, KST, Coppock, Market Profile and others deserve a second pass if wanted.
