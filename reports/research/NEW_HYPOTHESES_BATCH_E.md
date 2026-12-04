# Batch E — new market-structure hypotheses (unresearched)

Status: proposed, not tested. These are deliberately distinct from the existing price-structure, volume-spike, relative-strength and market-regime batches.
Data constraint: existing daily OHLCV snapshot only; no new candle download. Use LONG and SHORT where direction is meaningful. Futures excluded.
All thresholds must be frozen from training data; no candidate is a strategy until it survives chronological validation and a genuinely untouched test.

## E01 — Overnight gap continuation versus fade

**Idea:** The information in the overnight gap may behave differently from the prior multi-session trend. A gap against the prior trend that holds through the close may signal a genuine reversal; a gap with the trend may continue.

- At session open, calculate gap = open / previous close - 1. This is observable at the open.
- Calculate prior 5-session return using data through the previous close.
- Define gap magnitude using training-only quantiles, with separate positive and negative gaps.
- Test four pre-registered cells: with-trend gap continuation, against-trend gap continuation, with-trend gap fade, against-trend gap fade.
- Entry at the open after the gap is observed; measure open-to-close same-day return and next-open-to-close follow-through separately.
- Falsification: compare with matched gap-size and volatility controls; costs must include realistic open execution assumptions. Daily OHLC cannot model opening-auction slippage.

## E02 — Overnight / intraday return leadership

**Idea:** A stock's overnight return and intraday return may carry different predictive information. One component may reverse while the other persists.

- Decompose each session into overnight return (open / previous close - 1) and intraday return (close / open - 1).
- Rank each component cross-sectionally each day, using only data known at that time.
- Test whether overnight winners/losers reverse intraday or carry into the next session; separately test whether intraday winners/losers continue next day.
- Use equal-weighted LONG/SHORT legs and market-neutral spread; compare each component against simple close-to-close momentum.
- Falsification: control for gap size, market direction and volatility; avoid treating same-day close as known at the open.

## E03 — Failed overnight gap acceptance

**Idea:** A large gap that fails to hold in the direction of the gap by the close may reveal rejection of the new price level.

- At open, mark gap direction and size from previous close.
- At close, require close to cross back through a pre-registered fraction of the gap, or back through previous close; define thresholds on train only.
- Signal is only known at close; enter next open, not retroactively at the current open.
- Test fade of the gap over H=1/3/5 sessions, both gap directions.
- Falsification: compare with ordinary gap days and matched close-location controls; report how much of any edge is lost to next-open execution.

## E04 — Market breadth thrust and breadth-price divergence

**Idea:** The proportion of stocks advancing may contain information not captured by a median-return market proxy. A broad advance can differ from an index-like move led by a few names.

- For each date calculate advancing share, declining share, unchanged share, and advance-decline imbalance among symbols with valid data.
- Define breadth thrust as a train-quantile extreme in advancing share; define divergence when market proxy is positive but fewer than a train-quantile share of stocks advance, and vice versa.
- Test next 1/3/5/10-session market-proxy returns and equal-weighted LONG/SHORT cross-sectional outcomes.
- Falsification: leave-one-symbol-out tests; minimum cross-section; point-in-time universe caveat; compare with market-proxy return alone.

## E05 — Directional deceleration after a multi-session run

**Idea:** A long same-direction run whose daily price changes shrink may indicate exhaustion; alternatively, it may indicate orderly consolidation before continuation.

- Detect 3–6 consecutive sessions with same-sign close-to-close returns.
- Measure whether absolute daily returns are monotonically shrinking, and whether range/close location confirms or contradicts the run.
- Pre-register two competing hypotheses: deceleration reversal and deceleration continuation; do not select whichever wins on test.
- Signal at close after the run; enter next open; test both LONG and SHORT over H=1/3/5/10.
- Falsification: matched controls with same run length and cumulative return but no deceleration; remove outlier trades and inspect symbol/year breadth.

## E06 — Price-volume disagreement at the close

**Idea:** The close location within the day's range may reveal whether unusually high participation was absorbed or accepted, even when total range is ordinary.

- Use past-only median volume and median true range. Require volume above a train-calibrated threshold.
- Split observations by close location (upper/lower range quantiles fitted on train) and whether close-to-close return agrees with close location.
- Test acceptance (high volume + close near directional extreme) versus absorption (high volume + close away from directional extreme), LONG and SHORT.
- Falsification: compare with volume-only and close-location-only controls; control for liquidity proxy and volatility; minimum sample/breadth requirements.

## E07 — Cross-sectional dispersion compression after a shock

**Idea:** After a day of unusually wide dispersion across stock returns, a rapid compression may precede either broad mean reversion or renewed leadership. The direction must be determined without test-set selection.

- Calculate same-day cross-sectional return dispersion and its change from trailing 20-session median.
- Define shock and compression using training-only quantiles, requiring at least 10 valid symbols.
- Test two separately pre-registered outcomes: market-wide next-period volatility/return and long-weak/short-strong versus long-strong/short-weak spreads.
- Falsification: separate market-direction effects from relative spread; compare with dispersion level alone and matched volatility regimes.

## E08 — Multi-session close-location persistence

**Idea:** Repeated closes near the same side of each daily range may reveal persistent directional pressure even when close-to-close returns are small.

- Calculate close-location value (2*close-high-low)/(high-low), safely excluding zero-range bars.
- Require persistence for 3–5 sessions, but distinguish rising prices, falling prices and flat cumulative return.
- Test continuation and reversal as separate hypotheses, with next-open entry and H=1/3/5/10 exits.
- Falsification: compare against cumulative return and range-only controls; exclude illiquid/outlier symbols and require broad symbol/year support.

## Priority order

1. **E01/E02:** overnight vs intraday decomposition; uses directly observable OHLC fields and has clear executable timing.
2. **E04:** market breadth; a genuinely different market-state measure from median-return regimes.
3. **E03:** failed gap acceptance; clear event logic but next-open slippage is a major caveat.
4. **E05/E06:** price-path and participation interactions.
5. **E07/E08:** exploratory follow-ups if earlier batches show enough sample size.

## Common test protocol

- Freeze event definition, direction, timing and exits before examining validation/test.
- Fit thresholds only on train; use chronological train / validation / partial test and purge trades crossing period boundaries.
- Report LONG and SHORT separately; paired baskets only with explicitly correct signed P&L arithmetic.
- Use non-overlapping trades; stress 10/20/30 bps; report n, mean, median, win rate, profit factor, symbol/year breadth and top-winner concentration.
- Compare to matched controls and simple baselines; account for multiple testing.
- Report calendar/data-quality limitations. Do not claim portfolio CAGR or 15% annualized without a defensible allocation/concurrency model.
- Research only; no broker access, live orders, capital allocation or position sizing.


## Status update — E01/E02 first test completed

The first E01/E02 test is saved in [OVERNIGHT_GAP_INTRADAY_BATCH_E01_E02_BASELINE.md](OVERNIGHT_GAP_INTRADAY_BATCH_E01_E02_BASELINE.md).

- E01 large-gap fade, H1: positive mean and median in train, 2025 validation and 2026 partial test after 30 bps assumed round-trip costs. Promising research candidate only; opening-price execution is not yet validated.
- E02 cross-sectional overnight/intraday ranking: negative in 2025 and 2026 partial across both variants and all tested horizons. Rejected in its current form.
- E01 requires execution-delay, per-symbol threshold and robustness audits before any approval.


## E01 H1 robustness audit — decision updated

The frozen E01 audit is saved in [E01_H1_ROBUSTNESS_AUDIT_BASELINE.md](E01_H1_ROBUSTNESS_AUDIT_BASELINE.md).

- The same-day opening-price baseline remains positive at 30 bps, but this assumes a fill at the opening price after the gap is observed.
- Delaying entry until signal-day close turns the mean negative in train, 2025 and 2026 partial.
- Delaying entry until next-session open also turns the mean negative in all three periods at 30 bps.
- Per-symbol training-only q80 thresholds lower the 2026 partial same-day-open mean from +42.4 to +19.8 bps; delayed entry remains negative.
- Therefore E01 is **rejected as a tradable strategy in its current form**. Do not tune it further against the same validation/test data. Revisit only with intraday/auction data that can establish executable timing.


## Status update — E04 market breadth completed

The frozen Batch E04 baseline is saved in [MARKET_BREADTH_BATCH_E04_BASELINE.md](MARKET_BREADTH_BATCH_E04_BASELINE.md).

- Workflow #47212056588 passed all four unit tests, restored the persisted snapshot, completed the audit and uploaded the report artifact.
- E04A breadth-thrust continuation is rejected: H1/H3/H5 are negative in train, 2025 and partial 2026; H10 changes sign across periods.
- E04B breadth/price-divergence reversal is rejected: all horizons are negative in train and partial 2026, despite positive 2025 validation.
- Neither hypothesis is stable enough to advance. No evidence for a 15% annualized portfolio return.
- Keep the baseline frozen; do not optimize thresholds on the same validation/test periods.


## E05 directional deceleration — audit completed

- Baseline saved in [DIRECTIONAL_DECELERATION_E05_BASELINE.md](DIRECTIONAL_DECELERATION_E05_BASELINE.md).
- Workflow #47212658976 succeeded: six unit tests, compile check, persisted snapshot restore, research audit and artifact upload all passed.
- Reversal H1/H3/H5 is negative in train, 2025 and partial 2026. Reversal H10 is inconsistent and deteriorates in 2026.
- Continuation H1 is negative throughout; H3/H5/H10 are positive only in partial 2026 while train and 2025 remain negative.
- **Decision: reject E05 in its current form.** No robust edge or evidence of 15% annualized portfolio returns. Do not tune on the same periods.
- Caveat: first audit has no matched-control adjustment; 2026 is partial; next-open fill and flat costs are assumptions.


## E06 price-volume disagreement — audit completed

- Baseline saved in [PRICE_VOLUME_DISAGREEMENT_E06_BASELINE.md](PRICE_VOLUME_DISAGREEMENT_E06_BASELINE.md).
- Workflow #47213656090 passed five unit tests, restored the persisted snapshot, completed the audit and uploaded the report artifact.
- Acceptance H1/H3/H5 means are negative in train, 2025 and partial 2026; H10 is also not robust.
- Absorption H5/H10 show positive means in 2025 only, but the result is concentrated in very few symbols and turns negative in partial 2026.
- **Decision: reject E06 in its current form.** No robust edge or evidence of 15% annualized portfolio returns. Do not tune against the same periods.
- Data: 39 usable equities; last candle 2026-12-03; positive volume rows 41,436; zero invalid/duplicate bars; 1,122 unmapped calendar dates.


## E07 dispersion shock-compression — first audit completed

- Baseline saved in [DISPERSION_SHOCK_COMPRESSION_E07_BASELINE.md](DISPERSION_SHOCK_COMPRESSION_E07_BASELINE.md).
- Workflow #47214432882 passed all five unit tests, restored the persisted snapshot, completed the audit and uploaded the report artifact.
- E07 reversal H5 is the only paired-spread cell with positive mean in train, 2025 and partial 2026 at 30 bps: +13.0 / +29.6 / +45.2 bps per cohort. But the later samples contain only 6 and 8 cohorts and symbol breadth is weak.
- H10 reversal is outlier-sensitive; continuation variants and H1 fail consistency.
- **Decision: not approved.** Preserve reversal H5 as a frozen research candidate for a pre-registered matched-control audit; do not tune on the same periods.
- Data panel: 39 usable equities; 1,247 dates with >=10 symbols; training-only shock q80 = 2.3802% IQR; last stored candle 2026-12-03.


## E07 H5 matched-control audit completed

- Saved [E07_H5_MATCHED_CONTROL_BASELINE.md](E07_H5_MATCHED_CONTROL_BASELINE.md).
- Workflow #47251493266 passed tests and audit using the persisted snapshot; no candle download.
- Added non-overlapping H5 control windows and purged outcomes crossing train/validation/test boundaries.
- 39 equities, 1,247 panel dates, 67 raw events, 51 non-overlapping H5 treatment dates; matched sample 37 train, 6 in 2025, 8 in partial 2026 per control group.
- At 30bps, treatment net mean = +13.0 / +29.6 / +45.2 bps. Against ordinary matched controls, incremental mean = +47.5 / +8.7 / +100.5 bps, but training median difference is -3.8 bps and later sample sizes are only 6 and 8. Against shock-only controls, train median difference is -87 bps; results are unstable.
- **Decision: not promoted.** No robust evidence of incremental edge or 15% annualized portfolio performance. Freeze E07 H5 and require a larger future holdout; do not tune on these samples.


## E08 multi-session close-location persistence — first audit completed

- Baseline saved in [E08_CLOSE_LOCATION_PERSISTENCE_BASELINE.md](E08_CLOSE_LOCATION_PERSISTENCE_BASELINE.md).
- Workflow #47251868590 passed five unit tests, compile, persisted snapshot restore, audit and artifact upload; no candle download.
- 39 usable equities; 1,434 events; last candle 2026-12-03; 1,122 unmapped calendar dates.
- The only cell with positive means in train, 2025 and partial 2026 across H1/H3/H5/H10 is flat-regime continuation. H5 is the most balanced: +65.0 / +7.9 / +131.8 bps mean net at 30bps, with medians +30.3 / +3.0 / +48.8, n=166/71/69. Breadth: 14/19, 7/13, 8/11 symbols positive among those with >=3 trades.
- H10 is outlier-sensitive; H1 has negative medians; H3 2025 median is slightly negative. Flat-regime reversal is strongly negative.
- **Decision: not approved.** Freeze flat-continuation H5 as a research candidate for a pre-registered matched-control audit. The 2025 mean is small and the later sample is limited; no evidence of a 15% annualized portfolio return.


## Portfolio feasibility — E08 + false-breakdown SHORT (2026-12-04)

- Frozen portfolio simulation saved in [FROZEN_SIGNAL_PORTFOLIO_FEASIBILITY_V1.md](FROZEN_SIGNAL_PORTFOLIO_FEASIBILITY_V1.md).
- Workflow #47254047174 passed tests, restored the persisted snapshot and completed the portfolio run.
- Five slots at 20% each, no leverage, 10/20/30/50 bps assumed round-trip costs.
- At 30 bps, combined annualized return: train -1.09%, 2025 +6.47%, partial 2026 +29.63%; max drawdown in train -45.33%.
- Single-strategy ablations: E08 +6.82% / +0.02% / +21.06%; false-breakdown SHORT +5.53% / +16.75% / +18.15% (train / 2025 / partial 2026).
- **Decision: no stable 15% portfolio demonstrated.** The combination is weaker than false-breakdown alone in train and 2025, and the partial-2026 result is not a blind holdout. Do not tune the candidates on these same periods.


## E03 failed overnight gap acceptance — audit completed

- Baseline saved in [E03_FAILED_GAP_ACCEPTANCE_BASELINE.md](E03_FAILED_GAP_ACCEPTANCE_BASELINE.md).
- Workflow [#47255085212](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47255085212) passed unit tests, compile, restored the persisted snapshot and uploaded the report; no candle download.
- 39 usable equities; last candle 2026-12-03; 1,122 unmapped calendar dates. Training-only absolute-gap q80 = 0.9150% (19,791 training observations).
- Crucial execution rule: signal only after the gap-day close, enter next available instrument open. No same-day opening fill.
- 50% retracement fade H1 at 30bps: -13.7 bps in 2025 and +8.2 bps in partial 2026. Strict cross-through-previous-close H1: -14.2 / +26.3 bps.
- Both rejection definitions lose across 2025 and partial 2026 at H3/H5. H1 is period-dependent; ordinary-gap controls are diagnostic and not matched.
- **Decision: reject E03 as a tradable strategy in its current form.** No robust edge or evidence of a stable 15% annualized portfolio return. Do not tune against these same periods.



## E08 H5 matched-control audit — completed

- Baseline saved in [E08_H5_MATCHED_CONTROL_BASELINE.md](E08_H5_MATCHED_CONTROL_BASELINE.md).
- Workflow [#47255516550](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47255516550) passed unit tests, compile, persisted snapshot restore, audit and artifact upload; no candle download.
- Frozen E08 flat-continuation H5 treatment: 339 eligible events, 331 matched pairs (180 train, 79 in 2025, 72 partial 2026).
- At 30 bps, paired incremental mean/median: train +125.6/+26.1 bps; 2025 -7.2/-9.2; partial 2026 -30.7/-20.9. The control outperformed E08 in both later periods.
- Only 8/17 symbols with >=2 matched pairs were incrementally positive in 2025, and 7/16 in partial 2026. Training increment is outlier-sensitive.
- **Decision: do not promote E08 H5.** It does not show incremental advantage over matched ordinary flat-return windows in later periods. No evidence of a stable 15% annualized portfolio.
