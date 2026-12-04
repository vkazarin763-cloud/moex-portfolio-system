# OsEngine: feasibility check of five strategy ideas

Date: 2026-12-04  
Branch: `experiment/multi-timeframe-research`  
Scope: read-only feasibility review of five ideas selected from OsEngine. No live trading, broker access, or changes to the main branch.

## Decision summary

| OsEngine idea | Can current stored data test it? | Result of this quick check |
|---|---|---|
| `PairCointegrationSideTrader` | Partly. Daily share OHLCV can support a first cointegration screen, but synchronized pair construction, corporate actions/dividends, pair execution and borrow costs still need explicit treatment. | Not tested as a strategy yet. Requires a dedicated pair research module and matched pairs universe. |
| `FuturesScreenerLrAdaPc` | No. The current persisted snapshot used by the inspected research workflows is a bounded stock universe, not futures history. | Blocked by missing futures candle/contract-roll data. Do not proxy it with stocks. |
| `VolatilityAdaptiveCandlesTrader` | Yes, as a daily-OHLCV hypothesis, once the source rules are translated exactly. | Not an exact OsEngine reproduction in existing reports. A candle/volatility proxy can be tested next. |
| `ThreeSoldierVolatilityAdaptive` | Partly. Daily OHLC can test a simplified three-bar pattern, but not validate any intraday behavior. | Closest existing proxy, `three_bar_up_exhaustion` SHORT, failed 2025 validation despite a positive partial-2026 diagnostic. Not promoted. |
| `PriceChannelTrendAtrFilter` | Yes, daily OHLCV is sufficient for a first channel/ATR rule test. | Closest existing proxy, `range_expansion_breakout`, did not hold up between 2025 validation and partial-2026 test. Not promoted. |

## Existing test evidence (not exact OsEngine ports)

Two recent successful read-only research runs already provide relevant nearby evidence:

- [Price-action strategy pool run](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47115871936), artifact `price-action-research`.
- [Pattern event study run](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47120441966), artifact `moex-pattern-event-study-v1`.

### Channel / breakout proxy

The price-action pool's `range_expansion_breakout`, at 10 bp per side:
- LONG median instrument CAGR: validation 2025 **-3.45%**; partial-2026 test **+0.83%**.
- SHORT median instrument CAGR: validation **+0.54%**; partial-2026 test **-0.25%**.

This is not the exact OsEngine PriceChannelTrendAtrFilter implementation. The sign reversal across periods is enough to reject promotion and justify no parameter tuning on the same sample.

### Three-bar exhaustion proxy

The pattern event study's `three_bar_up_exhaustion` SHORT, 10-session holding horizon, at 10 bp per side:
- 2025 validation: 76 events, mean net result **-0.66%**, profit factor **0.81**.
- Partial-2026 diagnostic: 46 events, mean net result **+1.38%**, profit factor **1.58**.

The positive partial-2026 result is not a pass: validation is negative and the 2026 sample is small and diagnostic only. This is not the OsEngine ThreeSoldierVolatilityAdaptive strategy; it is only a related three-bar OHLC proxy.

## Data and interpretation limits

- Stored snapshot is daily stock OHLCV; it does not contain historical order-book depth or futures contract history.
- Official calendar mapping is still incomplete (1,122 unmapped dates in the earlier broad audit); weekday fallback dates are provisional.
- Research reports note missing corporate-action/dividend adjustments, short borrow, financing, taxes and market impact.
- Per-instrument medians and event-study observations are not an executable portfolio return.
- Partial 2026 results are diagnostic, not a basis for promotion.
- OsEngine source code is proprietary-licensed; this review describes ideas and does not copy its implementation.

## Next sensible order

1. Keep futures and order-book strategies blocked until suitable data is acquired.
2. Build exact, documented daily-OHLCV reproductions for `VolatilityAdaptiveCandlesTrader` and `PriceChannelTrendAtrFilter`; run LONG and SHORT separately with the same chronological windows and costs.
3. Build pair cointegration only after defining the pair universe and adjustment/borrow assumptions.
4. Do not promote any candidate unless it is positive net of costs in validation and a later untouched holdout, with sufficient trade count and breadth.

Research only. No live orders or broker actions.
