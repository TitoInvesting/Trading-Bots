---
id: cross-platform-prediction-rules
title: Multi-Platform Prediction Market Rules & Cautions
status: supported
agents: weather_high_meteorologist, weather_low_meteorologist, macro_cpi_yoy_economist, macro_jobless_claims_economist, btc_5m_student, btc_15m_student, decision, risk, meta
topics: rules, calibration, fees, settlement, cross-platform
written: 2026-12-01
---

## For the bots
- Use fresh owner-entered Rule Sheets only. Never guess fees, eligibility, cutoff, tie rules, or settlement sources. These are shadow observations, never orders.
- Weather: confirm the station and whether settlement uses CLI, METAR, Weather Underground, or Weather Company. Watch DST and local-midnight boundaries on daily highs/lows. Keep high and low calibration separate.
- BTC: distinguish Chainlink TWAP from CF Benchmarks BRTI. Five-minute windows face settlement manipulation risk; compare with 15-minute windows, but never blend their scorecards.
- Macro: distinguish BLS one-decimal Headline CPI-U from Core. Missing or anomalous source data means pass, never guess.
- The same underlying bet across apps is one combined risk exposure and one statistical sample. Never blindly hedge across venues with different rules or infer equivalent settlement from similar titles.
- Rank matched outcomes only after explicit fees. The displayed Kalshi formula is an estimate, not a replacement for an owner Rule Sheet.

## For the owner
Only public GET market data and offline forecasts are used. No trading credentials or order placement exist here.
The US public markets route is `/v1/markets`, as documented at https://docs.polymarket.us/api-reference/markets/get-markets.
Market readers return a single page, not an exhaustive inventory; unavailable executable asks remain missing.
Students are unvalidated baselines, not evidence of edge. Configure stations and match event IDs, bucket definitions, oracle, reference price, and time windows manually before any shadow bet.
