# Directional LONG/SHORT pilot — 2026-12-03

**Status:** exploratory, read-only pilot on the already archived 40-instrument MOEX candle sample. No new market-data download, no paper-ledger or live-trading changes.

## Result

The short side loses money in this simple SMA crossover pilot. A bearish-regime filter reduces the average short loss, but does not make the short side profitable. Long-only has the best average result, although the median instrument remains negative.

| Timeframe | Variant | Mean OOS return | Median OOS return | Positive instruments | Median max drawdown |
|---|---|---:|---:|---:|---:|
| Daily | LONG only | +1.43% | -1.97% | 16/40 | -15.43% |
| Daily | SHORT only | -3.81% | -3.92% | 11/40 | -9.94% |
| Daily | SHORT, bearish filter | -1.91% | -2.53% | 9/40 | -7.40% |
| Daily | LONG + filtered SHORT | +0.27% | -4.19% | 13/40 | -14.79% |
| Hourly | LONG only | +1.80% | -2.65% | 17/40 | -18.23% |
| Hourly | SHORT only | -4.65% | -4.96% | 11/40 | -10.42% |
| Hourly | SHORT, bearish filter | -3.60% | -3.05% | 12/40 | -8.58% |
| Hourly | LONG + filtered SHORT | -3.68% | -6.75% | 13/40 | -18.92% |

These are cross-instrument summaries, not portfolio returns. Do not compare daily and hourly return levels as if their test periods were identical.

## Reproducible pilot rules

- Universe: the same 40 instruments from the existing market-data archive.
- Out-of-sample segment: last 30% of each instrument's available rows; earlier rows provide indicator warm-up.
- Daily baseline: SMA(20) versus SMA(50).
- Hourly baseline: SMA(360) versus SMA(900), an approximate elapsed-time scaling of the daily lookbacks.
- Signal is formed at candle close and applied to the following candle's close-to-close return; no same-candle execution.
- LONG-only: hold +1 while fast SMA is above slow SMA; otherwise flat.
- SHORT-only: hold -1 while fast SMA is below slow SMA; otherwise flat.
- Filtered SHORT: hold -1 only when close is below the slow SMA and fast SMA is below slow SMA; otherwise flat.
- Combined filtered variant: +1 only when close and fast SMA are both above slow SMA; -1 only when close and fast SMA are both below slow SMA; otherwise flat.
- Cost proxy: 0.10% for each 1.0 unit of absolute position change (entry, exit, or reversal). This is a simplified fee/slippage assumption, not a verified broker fee schedule.
- Summary uses arithmetic mean and median of per-instrument compounded OOS returns; positive count is the number of instruments with return above zero. Median max drawdown is calculated per instrument.

## Interpretation and limitations

1. SHORT is the weakest side in this pilot. The bearish filter improves mean SHORT return by about 1.90 percentage points on daily bars and 1.05 points on hourly bars, but both filtered means and medians remain below zero.
2. LONG-only has a positive mean but a negative median and fewer than half the instruments profitable. It is not a validated profitable strategy.
3. Combining LONG with filtered SHORT does not produce a robust improvement: the median remains negative on both timeframes.
4. This is one simple strategy family, one chronological holdout, and a one-year sample. There is no walk-forward fold analysis, portfolio-level aggregation, benchmark comparison, borrow/short-sale constraints, corporate-action adjustment validation, or cost sensitivity grid.
5. The hourly and daily samples do not represent identical elapsed test windows. Their results are shown separately and should not be used to claim that one timeframe is superior.

## Decision

Do not disable SHORT permanently based on this pilot, and do not promote LONG to paper trading. Keep both directions in research. The next meaningful test is a longer-history walk-forward comparison with a common overlapping period, a benchmark, explicit shorting constraints, and cost sensitivity. No live orders are involved.
