# Daily strategy family discovery — results

**Workflow:** [GitHub Actions run #47112737854](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47112737854)  
**Commit:** `4fcde12cd73dc3c3767fcb8297969dbc357ea6f0`  
**Status:** completed successfully; no strategy promoted.

## Coverage and quality

- Raw daily candles: 46,634 across 40 stored instruments.
- Invalid OHLCV rows: 0; duplicate timestamps: 0.
- Final common panel: 26 instruments, 1,194 common trading dates, 2021-12-06 to 2026-12-03.
- 13 instruments removed to obtain a sufficiently long common-date panel; one additional instrument had insufficient history.
- Backtest window after 200-session signal warm-up: 2022-10-24 to 2026-12-02.
- Official calendar remains incomplete: 1,122 unmapped dates. Weekday source-date fallback was used; results remain provisional.

## Full-period results

All values are net of the stated 10 bp per 100% one-way portfolio turnover, including initial entry and final liquidation. Long-only equal-weight portfolios, up to 10 holdings, rebalanced every five common sessions.

| Method | Total return | CAGR | Max drawdown |
|---|---:|---:|---:|
| Momentum 60 | -15.57% | -4.04% | -62.25% |
| Momentum 120 | +12.56% | +2.92% | -48.45% |
| Mean reversion 20 | -16.98% | -4.43% | -62.84% |
| Donchian breakout 55 | -17.12% | -4.47% | -49.91% |
| Trend SMA 50/200 | +3.76% | +0.90% | -55.26% |
| Equal-weight buy-and-hold control | +7.47% | +1.77% | -62.69% |

## Deposit hurdle sensitivity

Constant annual compounding over the same full period, not historical bank-offer data:

| Constant annual rate | Compounded return |
|---|---:|
| 10% | +47.91% |
| 15% | +77.53% |
| 20% | +111.44% |

No candidate beat even the 10% constant-rate hurdle.

## Regime instability

Calendar-year total returns (%); 2026 is partial through 2026-12-03.

| Method | 2023 | 2024 | 2025 | 2026* |
|---|---:|---:|---:|---:|
| Momentum 60 | +119.99 | -29.86 | -8.64 | -36.04 |
| Momentum 120 | +72.45 | -4.92 | +10.58 | -38.72 |
| Mean reversion 20 | +10.67 | -17.73 | -6.45 | -27.91 |
| Donchian 55 | +21.28 | -4.76 | +15.63 | +19.63 |
| Trend SMA 50/200 | +102.11 | -21.37 | +6.42 | -41.24 |
| Equal-weight buy-and-hold | +52.41 | -15.47 | -0.89 | -28.48 |

The very strong 2023 results did not persist. Donchian was positive in 2025 and partial 2026 but negative over the full test period. This is not sufficient evidence of a stable edge.

## Decision

**Reject all five candidates for now.** Do not paper-trade or connect any of them to execution. The next research gate is to replace constant deposit scenarios with an official dated Bank of Russia deposit-rate series, improve historical calendar coverage, and independently validate any future candidate on a later untouched period. No parameter tuning is justified by this report.

## Reproducibility

The workflow restores the existing `market-data` GitHub Release snapshot and does not download historical candles again. Full JSON/CSV outputs are retained in the Actions artifact for this run.
