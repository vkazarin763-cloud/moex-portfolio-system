# Multi-timeframe research experiment

**Status:** read-only MOEX ISS retrieval, hourly/daily candle export, hourly-vs-daily session alignment checks, raw CSV audit, and weekly/monthly aggregation are implemented with unit tests. CircleCI successfully completed the first 40-instrument, 365-day probe on 2026-12-02. Strategy/timeframe returns have not been produced yet. The workflow downloads the official root and issuing PEM certificates, joins them into a dedicated CA bundle, and keeps normal certificate and hostname verification enabled. Transient ISS requests are retried up to three times. A five-share hourly-candle smoke test runs on PRs.
**Branch:** `experiment/multi-timeframe-research`
**Scope:** historical research only. No live execution, broker access, paper-ledger integration, or changes to the existing M2/M3 baseline.

## Objective

Determine whether monthly, weekly, daily, and hourly data improve the existing daily portfolio research, either independently or as a multi-timeframe filter/confirmation. Do not assume a shorter or longer timeframe is better.

## Variants to compare

1. Monthly-only signals.
2. Weekly-only signals.
3. Daily-only baseline (existing M2/M3 logic).
4. Hourly-only signals.
5. Weekly direction filter + daily selection/signals.
6. Daily signals + hourly entry/exit confirmation.
7. Weekly direction + daily selection + hourly confirmation.

Minute bars are deferred to a separate experiment. They require a separate intraday execution/cost model and should not complicate this first comparison.

## Data policy

- Use the M1 quality-approved share sample and report its bounded coverage; do not describe it as the full MOEX universe.
- Use MOEX ISS read-only public data. Record interval, board, symbol, request dates, first/last candle, candle count, duplicate timestamps, invalid OHLCV rows, and fetch failures. Export raw hourly and daily candles as per-symbol CSV files for reproducible downstream analysis.
- Verify MOEX ISS interval codes and availability before use. Do not silently substitute one interval for another.
- Weekly/monthly bars may be aggregated from validated daily bars only with explicit, deterministic calendar boundaries; label them as derived bars.
- Hourly bars must be fetched as hourly bars from MOEX ISS. Compare the dates containing hourly candles against dates with actual daily candles; report daily sessions with no hourly candles, but do not assume every clock hour must trade. If hourly history is shorter than daily history, report the actual coverage and compare only on a common overlapping period for the primary comparison.
- Exclude incomplete current weekly/monthly bars from signal generation. Handle exchange holidays and special sessions by exchange timestamps, not assumed calendar weekdays.
- Corporate-action and dividend adjustments are not yet verified; disclose this limitation.

## Fair comparison rules

- Keep the same eligible instruments, common date range, and chronological out-of-sample windows wherever data coverage permits.
- No look-ahead: a signal formed at a candle close may only affect a later tradable candle. For daily and slower bars, use the next session open as the conservative fill convention. For hourly signals, use the next hourly bar open.
- Apply consistent explicit fee and slippage assumptions. Also show a cost sensitivity grid; do not compare gross returns alone.
- Scale indicator lookbacks by elapsed time where that is the intended hypothesis. Document both the actual bar count and approximate calendar duration; do not equate 20 hourly bars with 20 daily bars.
- Keep the strategy family constant across timeframes for the primary comparison, then test multi-timeframe combinations separately. Avoid selecting the best timeframe and tuning its parameters on the same OOS windows.
- Preserve the existing daily baseline unchanged.

## Required outputs

For each variant and OOS window, report:
- instruments and usable sample count;
- data coverage and quality exclusions;
- total return, CAGR, max drawdown, Sharpe, volatility;
- number of position changes/trades, turnover, fees and slippage;
- positive instrument/window counts and cross-instrument median;
- sensitivity to costs and stability across windows.

Also report the benchmark and a simple control. Do not promote a variant solely because of the highest return; examine drawdown, turnover, sample size, and consistency across windows.

## Decision gate

A timeframe or combination can be considered for later paper-mode integration only if it:
1. passes data-quality and no-look-ahead tests;
2. is compared on a genuinely common overlapping period;
3. remains competitive after costs and cost sensitivity;
4. shows stability across multiple chronological windows and instruments;
5. does not owe its result to a single instrument or one market regime.

A failed or inconclusive result is a valid outcome. No strategy is automatically selected or promoted.

## Implementation sequence

1. Add and test MOEX ISS interval-aware candle retrieval, retries, raw hourly/daily exports, and session-alignment metadata. Implemented; live probe and five-share TLS smoke have passed.
2. Build deterministic weekly/monthly aggregation from validated daily candles and tests for calendar boundaries/incomplete bars. Implemented with incomplete current periods excluded by default.
3. Add a common strategy evaluator with timeframe-aware signal/fill timing.
4. Run independent timeframe variants and the multi-timeframe combinations.
5. Publish machine-readable reports and a concise comparison; only then revisit M4 integration.

## Explicit non-goals

- No changes to M2/M3 baseline results or strategy parameters.
- No M4 ledger connection in this experiment.
- No live or broker execution, no secrets, and no Telegram automation.
- No futures and no minute bars in this first experiment.


### Hourly probe pagination safeguard

The hourly data probe allows up to 30 ISS pages (15,000 rows) per instrument. The report explicitly marks `page_limit_reached`; any capped series must be excluded from a complete-window comparison or re-fetched with a larger cap. A full-year request is not assumed complete merely because the HTTP requests succeeded. Unit tests cover both capped and complete pagination.


### Raw hourly/daily dataset and alignment audit

The probe now fetches both actual hourly (ISS interval 60) and daily (ISS interval 24) candles for each selected instrument. It exports both raw series to `reports/multi_timeframe_candles/` and includes them in the workflow artifact. It compares observed hourly dates with actual daily trading dates and lists daily sessions without any hourly candle. This is a conservative first-pass audit: it does not label a partial intraday session as missing hours because valid session schedules, auctions, breaks, and no-trade intervals must be accounted for before such a conclusion.


### First CircleCI data probe — 2026-12-02

- CircleCI pipeline #2 passed on commit `9fb49f0`; both the unit-test job and MOEX data-probe job completed successfully.
- Scope: 40 of 77 M1-eligible share candidates, requested window 2025-12-02 through 2026-12-02.
- The per-instrument artifact contains 40 successful hourly/daily pairs. Recomputed from the 40-row instrument table: 13,200 daily candles and 199,694 hourly candles. Invalid OHLCV rows and duplicate timestamps were zero; no series hit the 30-page cap.
- All 40 instruments had at least one hourly candle on each date with a daily candle. This is date-level alignment only; it does not prove that all expected intraday hours are present. Some instruments had as few as one hourly candle on an observed session.
- Daily and hourly weekend-dated candles are not automatically discarded; the audit records them for review. Corporate-action and dividend adjustments remain unverified.
- A follow-up audit step now reads the actual exported CSV files, compares their valid row counts with the probe JSON, checks OHLCV and duplicates, reports weekend candles and sparse hourly sessions, and writes weekly/monthly bars derived from daily candles. Partial calendar periods crossing either edge of the requested date range are excluded.
- Machine-readable outputs: `reports/multi_timeframe_data_audit.json`, `reports/multi_timeframe_data_audit.csv`, plus per-symbol `*_weekly.csv` and `*_monthly.csv`.
- This probe is a data-quality milestone only. It is not a strategy backtest and does not establish profitability.
