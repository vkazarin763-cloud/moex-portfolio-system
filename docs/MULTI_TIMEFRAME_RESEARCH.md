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

- CircleCI pipeline #9 passed on commit `4ed8330`; both the unit-test job and MOEX data-probe/audit job completed successfully in 9m 13s.
- Scope: 40 of 77 M1-eligible share candidates, requested window 2025-12-02 through 2026-12-02.
- The raw-candle audit confirmed 40 successful hourly/daily pairs: 13,200 valid daily candles and 199,729 valid hourly candles. Invalid OHLCV rows, duplicate timestamps, metadata-count mismatches, and daily dates without an hourly candle were all zero. All 40 series stayed within the 30-page cap.
- The audit found 3,037 daily and 27,937 hourly weekend-dated candles. These are not automatically data errors: MOEX introduced weekend stock trading on 1 March 2025, and defines the additional weekend session as part of the next regular trading day. The current pipeline counts weekend-dated candles but has not yet remapped them to the exchange trading date.
- Eight instruments had sessions with only 1–5 hourly candles (324 such sessions total): VSYD 137, UKUZ 80, SAGO 54, KROT 40, AKRN 10, INCB 1, RBCM 1, NKNC 1. These remain usable for daily research but need a separate hourly liquidity/completeness filter.
- The audit produced 2,012 weekly and 435 monthly bars from daily candles. Important: these are currently calendar-date aggregates only. Until weekend-session timestamps are attributed to the next MOEX trading day, weekly/monthly bars are provisional and must not enter strategy backtests.
- Corporate-action and dividend adjustments remain unverified.
- A follow-up audit step now reads the actual exported CSV files, compares their valid row counts with the probe JSON, checks OHLCV and duplicates, reports weekend candles and sparse hourly sessions, and writes weekly/monthly bars derived from daily candles. Partial calendar periods crossing either edge of the requested date range are excluded.
- Machine-readable outputs: `reports/multi_timeframe_data_audit.json`, `reports/multi_timeframe_data_audit.csv`, plus per-symbol `*_weekly.csv` and `*_monthly.csv`.
- This probe is a data-quality milestone only. It is not a strategy backtest and does not establish profitability.


### MOEX weekend-session attribution — required before timeframe backtests

MOEX's official documentation confirms that the additional weekend stock session runs on Saturday and/or Sunday and is considered part of the next regular trading day. See the [MOEX weekend session description](https://www.moex.com/a8920) and its [March 2025 launch notice](https://www.moex.com/n77931).

The current data probe retains the ISS candle's calendar timestamp. The current weekly/monthly aggregator groups those daily rows by calendar week/month. This is not yet a safe exchange-session attribution rule around weekends and month boundaries. Therefore:

- Weekend candles are retained; they are not automatically treated as erroneous or deleted.
- Weekly/monthly bars from the current audit are explicitly provisional and excluded from strategy evaluation.
- The next data-engineering task is to map Saturday/Sunday session candles to the next MOEX trading date using the official trading calendar/session metadata, then re-aggregate and test week/month boundary cases.
- Hourly-only comparisons must also distinguish weekend session hours from weekday sessions and apply an instrument-specific eligibility/liquidity filter.
- Daily-only comparisons may proceed only after the daily bar semantics and weekend aggregation treatment are explicitly fixed and documented.

### First audit output — authoritative artifact counts

- Instruments: 40; status `ok`: 40; status not OK: 0.
- Valid candles: daily 13,200; hourly 199,729.
- Weekend-dated candles: daily 3,037; hourly 27,937.
- Invalid OHLCV rows: 0; duplicate timestamps: 0; metadata count mismatches: 0.
- Daily dates without any hourly candle: 0.
- Provisional derived bars: weekly 2,012; monthly 435.
- Eight instruments have at least one 1–5-hourly-candle session; total such sessions: 324.

### Official MOEX stock-calendar adapter — in progress

The repository now includes `scripts/multi_timeframe_calendar.py`, a read-only adapter for `/iss/calendars/stock.json`. It requests all calendar dates and reads MOEX's `tradedate`, `is_traded`, `trade_session_date`, and `reason` fields. The mapping deliberately uses MOEX's supplied `trade_session_date` for `reason=W` (weekend additional session); it does not guess the next trading date by adding calendar days. `reason=N` and `reason=T` map to their own tradedate; `reason=H` is marked non-trading. Unknown reasons, duplicate dates, and missing/invalid weekend mappings fail closed.

Unit tests cover Saturday/Sunday mapping to Monday, a weekend mapping across a public holiday, a transferred working day, duplicate rows, missing mapping, unknown reason, and a mapping that points backwards. CircleCI now fetches and stores the official calendar as `reports/moex_stock_calendar.json`.

**Important:** this is only the calendar ingestion/validation stage. Do not yet remap candle rows or enable weekly/monthly backtests until a live ISS calendar artifact confirms the actual field semantics and full date coverage. The next step is to compare calendar mappings against actual weekend-dated ISS candles, then implement deterministic OHLCV merging by the exchange-supplied trading date and test month/week boundaries.


## Multi-year historical extension (2026-12-03)

The persistent candle updater supports a resumable `--history-days` target depth. It checks each symbol's earliest stored candle and requests older data only when the target start date is not yet covered. Progress is recorded in `_history_extension.json` inside the persistent candle archive, so interrupted runs resume symbol-by-symbol and completed history is not fetched again. Normal subsequent updates continue to use the existing last-candle overlap logic. The research workflow defaults the target depth to 1,825 calendar days (approximately five years). The official MOEX calendar is fetched over the actual stored date range before session normalization and audit. A symbol is marked complete only when both hourly and daily fetches pass the existing status checks.
