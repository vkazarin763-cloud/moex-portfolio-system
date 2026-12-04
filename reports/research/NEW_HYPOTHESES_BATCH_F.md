# New Hypotheses Batch F — cross-sectional dependence and risk asymmetry

Date: 2026-12-04
Branch: `experiment/market-pattern-discovery`
Status: preregistered research candidates; not tested and not approved.
Data scope: existing persisted daily OHLCV equities snapshot only. No candle downloads. No futures.

## Purpose

Generate a genuinely new pool after completing the first-screen audits of A03-A05 and D01-D03. Avoid repeating:
- raw relative-strength ranking and pair spread from Batch C;
- volume climax/surge hypotheses from Batch B;
- overnight gap, breadth thrust, directional deceleration, price-volume disagreement and dispersion shock-compression from Batch E;
- simple candle rejection/inside-day/close-location patterns from Batch A.

## F01 — Market-adjusted residual shock and mean reversion

**Premise:** a stock-specific move unusually large relative to the market proxy may partially mean-revert, even when the raw stock return is not extreme.

**Frozen event definition:**
- Market proxy: median daily return across available equities; require at least 10 symbols on a date.
- Estimate each symbol's beta to the market proxy using the previous 60 valid paired sessions only; require at least 40.
- Residual = stock return minus beta × market-proxy return.
- Signal when residual is outside its training-only symbol-pooled q10/q90 thresholds.
- Trade opposite residual direction at next available open; H1/H3/H5/H10.
- Thresholds and beta estimates must use information available before the signal close.

**Falsification:** compare with raw-return shock, market-matched controls, and a no-beta baseline; inspect symbol/year breadth and top-winner concentration. Reject if residualization adds no incremental advantage.

## F02 — Cross-sectional correlation shock

**Premise:** unusually high average pairwise correlation may indicate a crowded market-wide move, after which individual stocks may become less synchronized and cross-sectional dispersion may normalize.

**Frozen event definition:**
- For each date, compute average pairwise Pearson correlation of daily returns over the trailing 20 common valid sessions for eligible symbol pairs; require at least 10 symbols and at least 15 paired observations per pair.
- Signal when market-wide average correlation exceeds its train-only q80 threshold.
- Do not assume a direction for the market. Evaluate two separate, predeclared outcomes: (a) next-5-session change in cross-sectional dispersion; (b) next-5-session change in average pairwise correlation.
- No trade is implied by this hypothesis.

**Falsification:** compare against unconditional changes and volatility-matched dates; test by year and number of eligible pairs. Reject if effect is explained by missing-symbol composition or volatility.

## F03 — Downside/upside semivariance imbalance

**Premise:** a persistent dominance of downside variation may contain information beyond total realized volatility.

**Frozen event definition:**
- For each symbol, calculate trailing 20-session downside and upside semivariance from returns strictly before the signal date.
- Imbalance = downside semivariance / (upside semivariance + small numerical epsilon).
- Signal when imbalance exceeds its training-only q80; classify current return shock direction using train-only q10/q90 of daily returns.
- Test both continuation and reversal directions after a negative shock, and both directions after a positive shock; keep these as separate cells.
- Entry next available open; H3/H5/H10.

**Falsification:** compare with total volatility and downside-volatility-only controls. Reject if semivariance imbalance adds no incremental information or effects reverse by year.

## F04 — Market-move concentration

**Premise:** market proxy moves driven by only a few extreme constituents may behave differently from broad participation moves, even after excluding standard breadth-thrust rules.

**Frozen event definition:**
- On each date, compute the share of total absolute cross-sectional return contributed by the three largest absolute symbol returns; require at least 10 symbols.
- Signal when concentration exceeds its train-only q80 and the market proxy return is non-zero.
- Test market-proxy direction continuation and reversal separately over H1/H3/H5.
- This is an event-study diagnostic first; no portfolio CAGR.

**Falsification:** compare with matched market-proxy return magnitude, realized volatility and number of available symbols. Reject if concentration has no incremental effect.

## F05 — Residual trend efficiency

**Premise:** a stock's directional persistence after removing market-wide movement may differ from raw-price trend efficiency and may identify genuinely idiosyncratic continuation or exhaustion.

**Frozen event definition:**
- Use the same past-only rolling 60-session beta and residual-return series as F01; require at least 40 valid paired observations.
- Residual efficiency = absolute sum of residual returns over 10 sessions divided by sum of absolute residual returns over those sessions.
- Event when residual efficiency exceeds its training-only q80 and cumulative residual return is outside train-only q33/q67 neutral band.
- Test continuation and reversal separately; entry next available open; H3/H5/H10.

**Falsification:** compare with raw-price efficiency and residual momentum alone; require positive incremental results in validation and test, symbol breadth and limited outlier dependence.

## Shared research protocol

1. Freeze exact formulas, thresholds, signal timestamps, direction, entry and exit before evaluating validation/test.
2. Fit all thresholds using training data only; never use future returns or test-period distributions for selection.
3. Chronological train / 2025 validation / partial-2026 diagnostic with exit-date purging.
4. Report LONG and SHORT or continuation/reversal cells separately; do not merge opposing effects.
5. For tradeable candidates, use next-session open entry and non-overlapping trades; stress 10/20/30 bps round-trip costs.
6. For non-trade event studies (F02), report changes in correlation/dispersion, sample sizes and matched unconditional controls, not P&L.
7. Report medians, means, win rate, profit factor where applicable, symbol breadth, year stability, sample size and outlier concentration.
8. Do not claim portfolio CAGR or 15% annualized return from event-level statistics.
9. Persist data quality diagnostics and state that calendar mapping is incomplete.
10. No broker integration, live orders, capital allocation or position sizing.

## Promotion rule

No candidate advances solely because a single period/horizon is positive. Require stable validation and later-period behavior, incremental advantage over its relevant control, meaningful sample breadth, cost resilience and no dependence on a few outliers. 2025 and partial 2026 have already been inspected in prior research and are not blind holdouts; a genuinely future holdout will still be needed.

## Planned execution order

1. F01 residual shock (clear event-level trading hypothesis).
2. F02 correlation shock (non-trading diagnostic; tests dependence structure).
3. F03 semivariance imbalance.
4. F04 market-move concentration.
5. F05 residual trend efficiency.

All five remain untested until a separate audit script and workflow are implemented.


## Audit status — completed

- Full results: [BATCH_F_AUDIT_BASELINE.md](BATCH_F_AUDIT_BASELINE.md).
- Successful workflow [#47257503434](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47257503434); tests and compile passed, persisted snapshot restored, no candle download.
- F01 residual shock: rejected as a general fade.
- F02 correlation shock: descriptive signal of correlation decline after high-correlation events; not a tradable strategy, effect weakens in partial 2026 and needs composition/volatility-matched controls.
- F03 downside semivariance + negative shock: reversal rejected. Continuation SHORT H5 retained only as a frozen research candidate for a separate matched-control audit; at 30bps net means: train +1.8bps, 2025 +54.5bps, partial 2026 +46.2bps. Not promoted.
- F03 upside-shock variants: unstable across horizons/periods; rejected.
- F04 concentration: positive H3 in 2025 but negative partial 2026; rejected.
- F05 residual trend efficiency: negative across later periods; rejected.
- 39 usable equities; last candle 2026-12-03; 1,122 unmapped calendar dates.
- No strategy approved; no proof of stable 15% annualized portfolio return.

## F03 H5 matched-control audit — completed, not promoted

- Report: [F03_DOWNSHOCK_H5_MATCHED_CONTROL_BASELINE.md](F03_DOWNSHOCK_H5_MATCHED_CONTROL_BASELINE.md).
- Successful workflow [#47279192937](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47279192937); tests/compile and stored snapshot restore passed; no new candle download.
- Frozen treatment: 20-session downside/upside semivariance ratio >= train q80 and daily return <= train q10; SHORT next open, exit after H5 sessions.
- Control: same symbol/split and high semivariance imbalance, but daily return above train q10; one-to-one matched on semivariance ratio, daily return, volatility and market context.
- 876 treatment events; 669 matched pairs (76.4% coverage): 345 train, 153 in 2025, 171 in partial 2026.
- At 30 bps, paired incremental mean: train +82.6 bps; 2025 +57.4 bps; partial 2026 -27.9 bps. Positive paired differences 53.6%, 52.9%, 45.0%.
- Treatment net mean: +36.0 / +33.2 / +97.0 bps; control net mean: -46.7 / -24.2 / +124.9 bps.
- **Decision: not promoted; unstable incremental edge.** Partial 2026 controls outperformed the signal. No evidence of stable 15% annualized portfolio return.
