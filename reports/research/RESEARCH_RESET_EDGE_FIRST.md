# Research reset — prove an edge before optimizing returns

Date: 2026-12-04
Repository: `vkazarin763-cloud/moex-portfolio-system`
Research branch: `experiment/market-pattern-discovery`
Status: methodology decision; research only.

## Decision

The immediate objective is **not** a fixed monthly or annual return target. The immediate objective is to establish whether any MOEX strategy has a repeatable positive expectancy after realistic trading costs.

A strategy with a small but robust edge is more informative than a high historical return that depends on one period, a few instruments, or parameter selection. Do not reject a candidate merely because it is below an illustrative return target; do reject it if the edge is not reproducible.

## Current evidence

- Batches A–H and the deferred A03–A05/D01–D03 audit have not produced a candidate that is stable across chronological periods.
- Batch H (2026-12-04) found no candidate to promote. Several positive cells reverse sign between train, 2025 and partial 2026; those later periods are not blind holdouts.
- The frozen E08 + false-breakdown SHORT combination did not establish robustness: at 30 bps its train annualized return was -1.09% with -45.33% max drawdown; 2025 was +6.47%; partial 2026 was +29.63%. The training drawdown and period instability are material.
- Existing daily-OHLC research uses 39 equities, incomplete calendar mapping, and excludes futures. Cost, corporate-action, dividend, borrow and execution assumptions remain limitations.
- MOEX Analyst is an external control/benchmark, not a strategy to copy. Its own API model is not independent proof of executable returns.

## Stop repeating failed work

1. Keep all completed batch reports and thresholds as immutable historical evidence.
2. Do not rerun or slightly retune rejected A/B/C/D/E/F/G/H hypotheses on the same samples.
3. Do not select the best horizon, instrument, regime or parameter cell after looking at the same validation/test periods.
4. Do not promote a strategy from trade-level mean alone or from a partial-year return.
5. Keep LONG and SHORT results separate before evaluating any combined portfolio.

## Next research priority: resolve the timeframe/data mismatch

A separate draft PR already exists on `experiment/multi-timeframe-research` (PR #8). It implements MOEX ISS hourly/daily retrieval, raw candle audits, and weekly/monthly aggregation, but its own methodology document says timeframe strategy returns have **not** yet been produced.

Continue that experiment without merging it or changing `main`:
1. Finish the bounded-universe data coverage and exchange-session attribution audit. Weekend-dated candles must be mapped according to MOEX session rules before weekly/monthly backtests.
2. Exclude sparse or incomplete hourly sessions by an explicit, predeclared rule; report the excluded symbols/sessions.
3. Build the common evaluator only after data checks pass. Use the same strategy family and common overlapping dates for monthly, weekly, daily, hourly, and multi-timeframe variants.
4. Respect tradable timing: signal at close, entry no earlier than the next available bar open. No same-bar fills or intrabar ordering inferred from OHLC.
5. Compare against cash and a transparent market baseline on identical dates.

Minute bars and futures remain separate follow-up research, not a reason to contaminate the first comparison.

## Evidence required before calling anything an edge

For every candidate, publish:
- exact signal definition, timestamp, entry, exit and non-overlap rules fixed before evaluation;
- usable sample size, instrument coverage, date coverage, exclusions and data-quality diagnostics;
- LONG and SHORT separately;
- gross and net results at pre-registered round-trip cost scenarios (at least 10/20/30 bps; higher where liquidity requires);
- mean and median net trade return, win rate, profit factor, and distribution/tail losses;
- chronological train/validation/test results, with a genuinely untouched future holdout when available;
- matched-control and naive-baseline comparisons;
- performance breadth by instrument, year and regime, plus contribution concentration;
- portfolio return and maximum drawdown only when a fully specified concurrency/capital model exists.

## Promotion rule

A candidate may advance only when its positive net expectancy:
- is not explained by one symbol, a few outliers, or one market regime;
- beats an appropriate matched control;
- survives realistic cost sensitivity;
- remains positive across more than one chronological window;
- is confirmed on data not used to invent or select the hypothesis.

If evidence is insufficient, label it inconclusive. If it fails, archive it. Neither outcome is a reason to optimize parameters against the failed sample.

## Scope and safety

- Research branch only; `main` remains untouched.
- No broker integration, real orders, paper-ledger integration, allocation or position sizing.
- No strategy is approved by this document.
