# Multi-timeframe research experiment

**Status:** data retrieval and calendar aggregation modules implemented with unit tests; no timeframe results have been produced yet. The initial failure was traced to MOEX's migration to Russian NCA TLS certificates. The workflow now downloads the official root and issuing PEM certificates from the government certificate distribution host, joins them with explicit PEM separators into a dedicated CA bundle, and keeps normal certificate and hostname verification enabled. A live SBER hourly-candle smoke test runs on PRs.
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
- Use MOEX ISS read-only public data. Record interval, board, symbol, request dates, first/last candle, candle count, missing dates, duplicate timestamps, invalid OHLCV rows, and fetch failures.
- Verify MOEX ISS interval codes and availability before use. Do not silently substitute one interval for another.
- Weekly/monthly bars may be aggregated from validated daily bars only with explicit, deterministic calendar boundaries; label them as derived bars.
- Hourly bars must be fetched as hourly bars from MOEX ISS. If hourly history is shorter than daily history, report the actual coverage and compare only on a common overlapping period for the primary comparison.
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

1. Add and test MOEX ISS interval-aware candle retrieval and data-quality metadata. Implemented; unit tests pass. Live probe is blocked by the CI runner's TLS trust environment, not by an ISS no-data response.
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
