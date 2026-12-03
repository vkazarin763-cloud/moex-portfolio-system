# Market Pattern Research Baseline

Status: frozen reference baseline, not an approved trading strategy.
Date: 2026-12-03
Repository branch: `experiment/market-pattern-discovery`
Source workflow: [#47182921307](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47182921307)
Artifact: `market-pattern-robustness-v2-walk-forward`

## Purpose

Keep this run as the fixed benchmark for all subsequent pattern-discovery experiments. New research must report whether it improves on this baseline using the same data snapshot, execution assumptions, and cost scenarios. Do not overwrite or retune this baseline after seeing new test results.

## Walk-forward protocol

- Equities only; stored market-data snapshot; no new candle download.
- For each test year (2024, 2025, 2026), rebuild candidate thresholds using data through year-2, select/rank using year-1 validation, and evaluate once on the test year.
- Test data is not used for candidate selection.
- Signal at session close; entry at next session open; exit at close after 1, 3, 5, or 10 held sessions.
- One open trade per instrument per candidate; test trades enter and exit within the test year.
- Round-trip cost stress: 10, 20, 30 bps.
- Candidate screening requires adequate train/validation observations and positive validation expectancy; top candidates are selected by validation trade expectancy.
- No combined portfolio CAGR, drawdown, or capital allocation is inferred from pooled trade-level results.

## Baseline summary at 30 bps

Number of selected candidates with at least 30 test trades and positive mean net trade result:

| Holding horizon | 2024 | 2025 | 2026 |
|---|---:|---:|---:|
| 1 session | 2/10 | 2/10 | 2/10 |
| 3 sessions | 2/10 | 7/10 | 4/10 |
| 5 sessions | 0/10 | 4/10 | 6/10 |
| 10 sessions | 4/9 | 3/10 | 5/10 |

These counts describe each year's independently reselected candidates. They do **not** mean the same candidate worked in every year.

## Interpretation and caveats

- The annual windows are distinct test windows, but adjacent training/validation windows overlap; results are not statistically independent.
- 2026 is partial through the last stored candle; cross-year trades are excluded.
- This is a research benchmark, not proof of a profitable strategy and not evidence of 15% annual portfolio return.
- Costs are flat assumptions; ticker-specific fees, slippage, dividends, corporate actions, taxes, financing and short-borrow costs are not fully modelled.
- Calendar mapping is incomplete and survivorship bias may remain.
- Futures are not included.
- Research only: no broker connection, capital allocation, or live orders.

## Rules for future experiments

1. Preserve this file and source artifact as immutable reference material.
2. Keep a separate experiment ID, code version, data snapshot ID, and parameter set for every new discovery.
3. Compare new candidates against this baseline at 10/20/30 bps, using the same entry/exit conventions.
4. Search both LONG and SHORT and allow indicator-free OHLCV, market-structure, cross-sectional, and regime-conditioned hypotheses.
5. Freeze candidates before evaluating each test window. Never tune parameters on the test set.
6. Report trade count, mean and median net bps, win rate, profit factor, instrument breadth, year-by-year stability, and uncertainty. Do not translate overlapping trade expectancy into CAGR.
7. Keep rejected candidates and negative results; do not silently delete failures.
8. Only after a candidate survives repeated out-of-sample tests, evaluate it in a realistic portfolio simulator with simultaneous positions and explicit capital/risk constraints.

## Correction to prior conversational interpretation

The walk-forward procedure reselects candidates separately for each test year. Therefore, a positive candidate found in one year's output is not automatically the same frozen rule in another year's output. Do not claim that a single unchanged SHORT rule has been validated across all three years based solely on the aggregate candidate counts.
