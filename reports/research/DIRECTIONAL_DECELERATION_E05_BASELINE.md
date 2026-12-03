# E05 — Directional Deceleration Audit Baseline

Status: **rejected as a robust strategy in the tested form**. Frozen exploratory audit; not an approved trading strategy.

## Frozen event and execution rules

- Universe: persisted daily OHLCV snapshot, 39 usable equities; one additional instrument excluded for insufficient history. Futures excluded.
- Event: 3, 4, 5 or 6 consecutive non-zero close-to-close returns, all with the same sign, with strictly monotonically shrinking absolute daily returns.
- Signal is known only after the final session closes.
- Entry: next available instrument open. Exit: close after H=1/3/5/10 instrument sessions.
- Two separately pre-registered directions: reversal (opposite the run) and continuation (same direction as the run).
- One open trade per symbol, variant and horizon; signals while a trade is open are skipped.
- Costs: assumed round-trip 10/20/30 bps. Main comparison below uses 30 bps.
- Train through 2024-12-31; 2025 validation; 2026 partial diagnostic. Trades crossing split boundaries excluded.

## Results at 30 bps

Mean net return per trade, bps (trade count in parentheses).

| Variant | Horizon | Train | 2025 | 2026 partial |
|---|---:|---:|---:|---:|
| Reversal | H1 | -47.8 (700) | -42.4 (282) | +2.9 (280) |
| Reversal | H3 | -49.3 (670) | -52.2 (271) | -79.3 (271) |
| Reversal | H5 | -42.8 (623) | -54.2 (247) | -128.4 (256) |
| Reversal | H10 | +27.8 (549) | -50.4 (216) | -180.4 (215) |
| Continuation | H1 | -12.2 (700) | -17.6 (282) | -62.9 (280) |
| Continuation | H3 | -10.7 (670) | -7.8 (271) | +19.3 (271) |
| Continuation | H5 | -17.2 (623) | -5.8 (247) | +68.4 (256) |
| Continuation | H10 | -87.8 (549) | -9.6 (216) | +120.4 (215) |

Additional diagnostics:
- Reversal H1/H3/H5 is negative in all three periods; H10 changes sign and then deteriorates sharply in the partial 2026 period.
- Continuation H1 is negative in all periods. H3/H5/H10 turn positive only in partial 2026, while train and 2025 remain negative.
- Positive means in selected 2026 continuation horizons are not supported by the earlier periods; H5/H10 medians remain small relative to their means, indicating skew/outlier sensitivity.
- No horizon/direction has consistent positive mean across train, validation and partial test.

## Data quality and limitations

- 39 usable equities; one excluded for short history.
- Latest stored candle: 2026-12-03.
- Calendar coverage is incomplete: 1,122 unmapped calendar dates; instrument-local sessions are used.
- The persisted loader excludes instruments with invalid/duplicate rows and requires at least 260 daily bars.
- Next-open fills are assumed; daily data cannot validate opening execution or slippage.
- No matched-control adjustment in this first audit. Run length, cumulative return and volatility may confound the pattern.
- 2026 is partial and is not a blind independent test. Multiple-hypothesis risk remains.
- Flat transaction costs are assumptions; spread, slippage, financing, borrow, dividends, corporate actions, taxes and market impact are not fully modelled.
- Trade expectancy is not portfolio CAGR or drawdown. No allocation, concurrency or capital-constraint model was used.

## Decision

Reject E05 in its current form. Do not tune run lengths or choose a direction based on this same validation/test sample. If revisited, use a separately pre-registered matched-control design and a genuinely new future holdout. This audit provides no evidence of a stable 15% annualized portfolio return.

Research only: no broker access, live orders, allocation or position sizing.
