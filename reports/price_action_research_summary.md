# OHLC-only price-action pool — corrected first test

**Workflow:** [GitHub Actions run #47115770540](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47115770540)  
**Research code commit:** `00b7ca3e448c6a6bef44f195a2e4ded3c6c70a2e`  
**Status:** completed successfully; no strategy qualified for the 15% annualized target.

## Scope and data audit

- Eight preregistered OHLC-only strategies; LONG and SHORT tested separately.
- Daily candles only. Hourly variants are deferred until intraday session attribution and stop execution are audited separately.
- 40 instruments, 46,634 raw daily rows, zero invalid OHLC rows and zero duplicate timestamps.
- Existing GitHub Release market-data snapshot restored; no historical candle download.
- 5,472 instrument/strategy/direction/period/cost result rows.
- 3,702 trades in the 2026 partial test at 10 bps per side across all strategy/direction combinations.
- Official calendar remains incomplete: 1,122 unmapped calendar dates; 22,984 candle rows used weekday source-date fallback and 100 unmapped weekend rows were excluded. Session alignment is provisional.

## Best untouched-test results

Median per-instrument CAGR, not a portfolio CAGR. Test period is 2026-01-05 through 2026-12-03 (partial year).

| Strategy | Direction | 5 bps/side | 10 bps/side | 20 bps/side | Positive instruments at 10 bps |
|---|---|---:|---:|---:|---:|
| Inside-bar release | SHORT | +6.85% | +5.34% | +2.36% | 22/40 |
| Range expansion breakout | LONG | +1.33% | +0.83% | -0.06% | 25/40 |
| Two-bar swing reversal | LONG | +0.88% | +0.55% | -0.90% | 22/40 |

No candidate reached 15% annualized, even at the lowest tested cost assumption.

## Why the apparent leader is rejected

Inside-bar SHORT was the strongest 2026 partial-test result at 10 bps per side, but it failed both earlier periods:

| Period | Median per-instrument CAGR | Positive instruments |
|---|---:|---:|
| Train (2022-10-24 to 2024-12-30) | -4.05% | 14/35 |
| Validation (2025-01-03 to 2025-12-30) | -5.85% | 12/39 |
| Untouched test (2026-01-05 to 2026-12-03, partial) | +5.34% | 22/40 |

At 10 bps per side, its median mark-to-market drawdown was -11.91%; median worst individual trade was -4.27%. The positive partial 2026 result does not compensate for negative training and validation performance.

## Decision

**Reject all eight strategies as qualifying candidates.** None meets the 15% annualized net-return objective or demonstrates the required stability across chronological periods. Do not promote any candidate to paper or live execution.

This eliminates the first fixed-definition OHLC-only batch. It does not prove that indicator-free trading is impossible; it shows that these exact daily rules and exits did not demonstrate the required edge.

## Method and limitations

- Signals use completed daily candles; entry is at the next daily open.
- Structural stops use the signal-bar low for LONG and high for SHORT. A gap through the stop fills at the open; otherwise at the stop level.
- Trades are prevented from crossing train, validation, and untouched-test boundaries.
- Drawdown is measured on the active-trade mark-to-market path, including structural stop fills. Median drawdown excludes instruments with no trades; active instrument counts are reported separately.
- Costs are charged on entry and exit at 5, 10, and 20 basis points per side.
- The 2026 test is partial, so annualized returns are provisional.
- Median per-instrument CAGR is not an investable portfolio result; no portfolio construction or capital allocation was tested.
- Daily OHLC cannot resolve the true intraday path of a stop.
- No order-book/volume imbalance, corporate-action/dividend verification, short borrow, financing, taxes, or market impact.
- The stored universe is a bounded stock sample and may have survivorship bias. Futures are not included.
