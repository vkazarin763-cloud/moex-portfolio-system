# Multi-timeframe strategy runner — pre-run methodology audit

Date: 2026-12-04
Branch: `experiment/multi-timeframe-research`
Scope: static review of `scripts/multi_timeframe_strategy_research.py` and its workflow. No new candle downloads and no strategy conclusions.

## Finding

**Do not treat the current runner's output as a fair daily-versus-hourly comparison yet.** The script is executable, but several design choices prevent its results from answering the intended question.

## Issues requiring correction before interpretation

### 1. Daily and hourly out-of-sample windows are not aligned

The runner applies the same calendar-day cutoff independently to each series, then starts OOS at half of each series' selected bar count. Daily and hourly series can have different start dates, missing sessions, sparse hourly coverage, and different numbers of observations. Consequently their OOS windows do not necessarily share the same start/end dates.

Required correction: compute explicit calendar boundaries once per symbol/horizon, then select both daily and hourly observations against those exact boundaries. Publish the exact OOS date range for each pair and compare only the intersection.

### 2. The walk-forward folds are not independently evaluated

The current code calls the second half of the sample three sequential folds, but it does not fit or update anything between folds. The SMA rules are fixed throughout. Concatenating the three fold returns into one equity path is not a meaningful walk-forward advantage and can hide fold-level instability.

Required correction: report each chronological fold separately and an aggregate only as a secondary summary. Fixed-rule tests should be labelled fixed-rule chronological OOS, not adaptive walk-forward.

### 3. No matched baseline or market exposure control

The current report groups independent instrument returns by timeframe/direction, but has no buy-and-hold, cash, random-position, or matched-exposure benchmark. A trend-following result can simply reflect market drift.

Required correction: for each instrument and exact OOS window, report cash, buy-and-hold, and a matched-exposure control. For LONG/SHORT, preserve direction-specific results and include LONG_SHORT only as a separate combined diagnostic.

### 4. No investable portfolio result

Per-instrument median CAGR is not portfolio CAGR. The current runner does not specify concurrency, simultaneous signal handling, cross-instrument weighting, cash treatment, or a portfolio equity curve.

Required correction: first publish per-instrument evidence; only after a candidate passes that screen, build a separate portfolio simulator with fixed, pre-registered rules. Do not infer a portfolio return from median instrument CAGR.

### 5. Fold boundary turnover is not fully charged

Each fold resets the prior position to flat. The code charges entry/change costs inside the fold but does not explicitly charge liquidation of the final position at the fold boundary. This can understate costs.

Required correction: charge the close-out transition at each fold end, and test that a constant long/short position pays entry and exit costs exactly once.

### 6. Sparse hourly sessions are reported but not excluded

The runner records sessions with 1–5 hourly bars, but still includes those hourly observations in strategy calculations. This can distort bar-count lookbacks and make “130/325 hourly bars” inconsistent in elapsed market time across instruments.

Required correction: pre-register a session completeness/liquidity rule, exclude or separately classify affected instruments/sessions, and publish the resulting sample coverage. Do not silently drop isolated bars or assume every session has a fixed number of hourly candles.

### 7. Cost model is a single flat assumption

The current 10 bp per unit position change is useful as a first screen, but it is not ticker-specific and does not model spread, market impact, short borrow/financing, or instrument-specific fees.

Required correction: retain 10 bp as a labelled baseline and add at least 5/10/20/30 bp sensitivity. State clearly that SHORT results exclude borrow/financing until these are sourced.

### 8. Weekly/monthly variants are not implemented in this runner

The script tests daily and hourly SMA variants only. Weekly/monthly bars are generated separately and are explicitly provisional pending correct session attribution. Do not describe this runner as a complete monthly/weekly/daily/hourly comparison.

Required correction: validate session attribution first; only then add weekly/monthly variants on the same common date windows.

## Existing data status

The earlier 40-instrument one-year probe recorded:
- 40 successful daily/hourly pairs;
- 13,200 valid daily candles and 199,729 valid hourly candles;
- zero invalid OHLCV rows and duplicate timestamps;
- zero daily sessions without any hourly candle;
- 3,037 daily and 27,937 hourly weekend-dated candles;
- 324 sessions with only 1–5 hourly candles across eight instruments;
- 1,122 unmapped calendar dates.

The weekend observations are not automatically errors: MOEX's weekend session attribution must be respected. The calendar mapping is still incomplete, so weekly/monthly aggregation remains provisional. The earlier probe covered 40 of 77 M1-eligible candidates and a one-year request; it is not a five-year strategy result.

## Next implementation order

1. Correct common date windows and fold reporting.
2. Add explicit fold-boundary liquidation costs and unit tests.
3. Add cash, buy-and-hold, and matched-exposure controls.
4. Add a pre-registered sparse-hourly-session eligibility rule and report excluded coverage.
5. Run daily/hourly comparison only after tests pass.
6. Keep weekly/monthly blocked until official session-date attribution is validated.
7. Do not create a portfolio CAGR until a candidate survives per-instrument OOS, controls, costs, and stability checks.

## Decision

**No strategy is promoted and no return conclusion is made from the current multi-timeframe runner.** This audit is a methodology gate, not evidence that the underlying SMA strategy wins or loses.

Research only: no broker access, orders, portfolio allocation, or changes to `main`.
