---
id: schwager-wizards-marcus
title: Market Wizards (Jack Schwager), Michael Marcus interview only
source: YouTube audiobook transcript supplied by Tito, private research use
status: untested
agents: decision, risk, meta, pattern
topics: risk, position-size, stops, winners, overtrading, drawdown, regime, edge-decay
written: 2026-11-15
coverage: one interview (Michael Marcus), about 13K words; the rest of the book not supplied
---
# Market Wizards (Schwager): Michael Marcus interview, concept notes

Status: UNTESTED IDEAS. Nothing here changes code, limits or strategy until paper-trading scorecards support it.
Source: YouTube audiobook transcript supplied by Tito (private research use). Own words; no passages copied. Not part of the shareable copy.
Coverage: this transcript holds only the first interview (a 1980s commodity and currency trader). More files are needed for the other traders.

## The interview in one paragraph
Marcus wiped out several early accounts by putting everything on one idea. He recovered by learning trend following, cutting losses, committing to an exit before entry, and trading only when several independent factors agreed. He later saw his edge fade as professional money crowded the markets.

## For the bots
(Advisory background only. Never overrides the hard limits, the circuit breaker or a strategy's written rules.)
- Size by idea, not by order: related positions (two correlated markets) count as ONE idea for risk. His beginner rule was under 5% of capital per idea; our limits are tighter and win.
- Pick the exit before the entry and place the stop in the market. A trade that feels wrong right after entry may be closed at once; re-entry later is allowed.
- Cutting losers and letting winners run matter equally; losers cannot be paid for without winners. Review whether exits cut winners early (compare average win with what the trade did afterward).
- Wait for confluence: act on setups where several different signals (context, chart, how the market reacts) agree. Fewer trades is often the edge; flag strategies whose trade count rises while average result per trade falls.
- Market reaction to news: if good news fails to lift a market, or a market lags peers on a shared move, that is a weakness signal. Candidate rule to test: bad reaction to good news lowers conviction on longs.
- Equity-curve check: if the account's equity trend is down, or losses come faster than gains were made, cut size and re-evaluate. Do not trade heavier to win it back. After a losing streak, stepping back for a defined period beat fighting.
- Edge decay: simple setups fade as more traders use them. Compare the recent block with the long-run average and flag a drop.
- Unexplained sharp move against a position: reduce first, look for the reason after.
- Extreme volatility or runaway momentum is a reason to reduce or exit, not add.
- Do not follow another source's call without the strategy's own rule behind it; borrowed trades get abandoned at the first loss.
- Early success may be just a strong market, so judge skill over varied conditions.

## Cautions
- Anecdotes from one trader, remembered after the fact; survivorship bias applies.
- Era-specific: limit-move futures and floor trading no longer match today's markets; the "buy overseas gold ahead of TV news" story is not a method.
- Several figures (position sizes, returns) are spoken from memory and unverified.
- Transcript captions are noisy.
- Candidate rules need paper-trading tests before use.
