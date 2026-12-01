---
id: core-survival-rules
title: Standing Operating Rules (How We Do Not Lose)
status: supported
agents: math, pattern, decision, risk, meta, news
topics: risk, discipline, validation, costs, process
written: 2026-12-01
---

## For the bots
1. Assume no edge until out-of-sample data and 30+ trades beat the required t-stat; insufficient data or skip is valid.
2. Require positive results after pessimistic fees, spreads and slippage.
3. Never widen stops, average down into losers or oversize after wins; survive first.
4. Missing or stale market/venue rules: never guess; fail closed and skip.
5. Prefer fewer, cleaner setups over high-frequency churning.

## For Tito
Prove strategies on paper before considering any live decision. Respect the spending cap and hard stop date: stop spending when either says to stop and review failing ideas rather than chasing losses. Judge success by payouts minus all costs, not simulated account balances. Keep long-term savings separate from bot experiments.
