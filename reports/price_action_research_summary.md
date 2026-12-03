# OHLC-only price-action pool — first test results

**Workflow:** [GitHub Actions run #47115114361](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47115114361)  
**Commit:** \`25e993a9c5b954628bc3531f87083d44065981c7\`  
**Status:** completed successfully; no strategy qualified.

## Scope and audit

- Eight preregistered OHLC-only strategies, LONG and SHORT tested separately.
- Daily candles only. Intraday/hourly variants are deferred until session alignment is separately audited.
- 40 stored instruments; 40 passed basic OHLC and duplicate-timestamp checks.
- No historical candle download; the workflow restored the existing GitHub Release snapshot.
- 5,472 instrument/strategy/direction/period/cost result rows.
- 3,719 trades in the 2026 partial test at 10 bps per side across all strategy/direction combinations.
- Official calendar remains incomplete: 1,122 unmapped dates. Weekday source-date fallback was retained; unmapped weekend dates were excluded. Calendar alignment is provisional.

## Best-looking candidates — 2026 partial test

Median per-instrument CAGR, not a portfolio CAGR:

| Strategy | Direction | 5 bps/side | 10 bps/side | 20 bps/side | Positive instruments at 10 bps |
|---|---|---:|---:|---:|---:|
| Inside-bar release | SHORT | 8.22% | 6.82% | 3.70% | 25/40 |
| Range expansion | SHORT | 2.25% | 1.46% | -0.09% | 20/40 |
| Range expansion | LONG | 1.34% | 0.84% | -0.05% | 25/40 |
| Two-bar swing reversal | LONG | 0.88% | 0.55% | — | 22/40 |

No candidate reached 15% annualized, even at the lowest cost assumption.

## Why the apparent leader is rejected

Inside-bar SHORT was the strongest 2026 partial-test result, but it failed earlier periods:

| Period | Median per-instrument CAGR at 10 bps/side | Positive instruments |
|---|---:|---:|
| Train (2022-10-24 to 2024-12-31) | -3.54% | 14/35 |
| Validation (2025) | -5.38% | 13/39 |
| Untouched test (2026 partial) | +6.82% | 25/40 |

It does not demonstrate repeatable profitability. The positive 2026 result is not enough to promote it.

## Decision

**Reject all eight strategies as qualifying candidates.** None meets the 15% annualized net-return objective or the required validation robustness. Do not paper-trade or connect any to execution.

The result is useful because it eliminates the first batch of price-action hypotheses without parameter tuning. It does not prove that indicator-free trading is impossible; it says these exact definitions, exits, daily timeframe, and current sample did not demonstrate the required edge.

## Method and limitations

- Signals are formed on completed daily bars; entry occurs at the next daily open.
- Structural stop is the signal-bar low for LONG or high for SHORT. A gap through the stop fills at the open; otherwise at the stop level.
- Fixed maximum holding periods were preregistered per strategy; no parameter optimization.
- Costs are charged on entry and exit at 5, 10, and 20 basis points per side.
- The 2026 test is partial, so annualized returns are provisional.
- Median per-instrument CAGR is not an investable portfolio result; no portfolio construction or capital allocation was tested.
- Daily OHLC cannot resolve the true intraday path of a stop.
- No order-book/volume imbalance, corporate-action/dividend verification, borrow availability, financing, taxes, or market impact.
- The stored universe is a bounded stock sample and may have survivorship bias.
