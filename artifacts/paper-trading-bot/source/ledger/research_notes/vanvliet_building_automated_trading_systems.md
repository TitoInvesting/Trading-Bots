---
id: vanvliet-bats
title: Building Automated Trading Systems (Ben Van Vliet, 2007)
source: PDF of the book supplied by Tito, private research use
status: untested
agents: meta, decision, risk
topics: system-design, logic-map, data-mapping, stage-gates, buy-vs-build, profitability-factors, software-quality
written: 2026-11-15
coverage: introduction and the Section IV design chapters (41-42) read; chapters 2-40 are C++/.NET programming tutorials and were not read; chapters 43-46 (class design and sample systems) only seen in the table of contents
---
# Building Automated Trading Systems (Van Vliet): concept notes

Status: UNTESTED IDEAS. Nothing here changes code, limits or strategy until paper-trading scorecards support it.
Source: the book as a PDF supplied by Tito (private research use). Own words; no passages or code copied. Not part of the shareable copy.
Coverage: mostly a C++/.NET programming book from 2007, so almost none of it applies to our Python-style build. Only the design chapters carry ideas.

## The book in one paragraph
Four disciplines build a trading system: computer science, quantitative finance, trading strategy and quality management. The book is only about the first; its last section adds how to plan and gate a system's development.

## For the bots
(Advisory background only. Never overrides the hard limits, the circuit breaker or a strategy's written rules.)
- Map the logic before coding. Even a moving-average crossover has many states (price versus both averages, times long/short/flat, plus crossover detection, stops, partial fills). Missing any state makes the system fail. Draw a logic map as documentation and change it first whenever the logic changes. Applies to our circuit-breaker checks and strategy rules.
- Map data before coding: for every component (calculation, trade, risk, accounting) write down what data goes in and out, in what format. Example failure: a price arriving as a string without its decimal point. Add input validation on every feed (relates to the data health monitor).
- Buy vs build: licensed software can supply exchange connections and order entry; the cost is lost control over functionality and speed, plus glue code. Useful when choosing between the broker platform's API and our own connector.
- Stage-gate development (K|V method): research and document the calculations, then back test, then implement, then manage portfolio and risk, repeating for improvement. At the end of each stage a review decides to kill, go back, hold or continue, checking deliverables, profitability, technical feasibility, scalability and risk. Candidate for our own go-live graduation steps (already advisory only, Tito decides).
- Requirements are the hardest part of building software: decide exactly what to build before building it. Fits the "spec first" habit.
- Ten factors that affect profitability: speed, the trade selection algorithm, commissions and exchange fees, margin rates, taxes, order-management logic (partial fills, timing), efficiency of development, efficiency of management, ability to redevelop and improve, and risk management including knowing when to shut a system down. Add shutdown criteria to each strategy.
- Strategy edges decay, so cheap and fast iteration matters; a system that is stable and well designed can run for long periods, while one built on random events behaves erratically. Blaming the computer for what is a strategy failure is a common error.
- If average profit per contract is smaller than the round-turn commission, the strategy cannot make money (costs check).
- Speed factors (code efficiency, hardware, multitasking, network, distance to exchange, time of day) matter mainly for high-frequency work; Lucid bans HFT, so these are low priority for us.

## Cautions
- 2007 book, Windows and C++ focus, high-frequency framing; our system is API-driven and slower.
- Only the design chapters were read; the sample systems and class designs were not.
- The author sells the K|V method; treat the stage gates as a checklist idea, not proof it works.
