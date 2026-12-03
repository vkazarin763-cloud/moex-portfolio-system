# Market Regime Hypotheses Batch D — frozen research baseline

Branch: `experiment/market-pattern-discovery`  
Final successful workflow: [run #47208964925](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47208964925)  
Artifact: `market-regime-batch-d-v1` (ID `15774543392`)  
Final commit: `ff4bfc179400331ef06ecaacfc53a6841e227ec1`  
Data: saved daily-equity snapshot only; no candle download.

## Method

- 39 usable equities; one additional symbol excluded for insufficient history.
- Market proxy: median of available per-symbol daily close-to-close returns; require at least 10 symbols per date. This is not an official MOEX index.
- Regime features use the previous 20 market-proxy sessions. Train-only thresholds are frozen for 2025 and 2026:
  - Trend threshold: 67th percentile of the absolute 20-session market-proxy return = 6.89%.
  - Up/down only when absolute trend exceeds 6.89%; sign determines direction. Otherwise sideways.
  - High volatility when trailing 20-session proxy volatility exceeds train median = 1.038%.
- D01 market trend: in up regime LONG all eligible symbols; in down regime SHORT all; flat in sideways.
- D02 sideways cross-sectional reversal: only in sideways regime; rank 5-session individual returns ending 5 sessions before signal; LONG bottom quintile and SHORT top quintile.
- Horizons 1, 3, 5, 10; signal close, entry next available instrument open, exit after H instrument sessions; cohorts every H union-calendar dates.
- Costs: 10/20/30 bps per trade; headline below uses 30 bps.
- Split boundaries purge trades whose exit date crosses the period end.

## Main results at 30 bps

### D01 — market trend: SHORT in down regime

| Horizon | Train mean / median | 2025 validation mean / median | 2026 partial mean / median |
|---:|---:|---:|---:|
| H1 | -11.5 / -1.1 | -0.3 / +6.5 | +1.6 / -5.9 |
| H3 | -16.8 / -3.7 | +54.9 / +2.7 | +8.7 / -12.0 |
| H5 | -121.7 / -79.8 | +72.7 / +5.0 | +88.0 / +50.5 |
| H10 | -128.6 / -93.4 | +121.4 / +56.9 | -179.9 / -54.8 |

H5 is the most interesting in 2025/2026, but train is strongly negative. It is not robust across periods and is rejected as a strategy. H10 reverses sharply in 2026. H1 is approximately flat and H3 is weak.

### D02 — sideways cross-sectional reversal

| Horizon | Train mean | 2025 validation mean | 2026 partial mean |
|---:|---:|---:|---:|
| H1 | -28.5 | -31.4 | -39.9 |
| H3 | -27.2 | -25.6 | -49.6 |
| H5 | -25.9 | -37.0 | -60.5 |
| H10 | -131.1 | -63.8 | -8.3 |

No horizon produced a positive mean in all three periods. Reject.

## Volatility filter observation

D01 conditioned on low-volatility dates shows a possible pattern at H3/H5, but it does not meet the robustness bar:

- H3 low-vol mean at 30 bps: train +8.8 bps (median +32.1), 2025 +147.6 (median +128.6), 2026 +27.7 (median -37.3). The 2026 median is negative and win rate is only 45.1%.
- H5 low-vol mean: train -67.0 bps, 2025 +231.3, 2026 +250.8. The train period is negative; validation has only 16 cohorts and 76 trades. This is not independent confirmation.
- High-volatility results are materially worse, especially in the partial 2026 H5 sample.

These are observations for a future pre-registered audit, not a selected or approved strategy.

## Symbol breadth and concentration

- D01 down-regime H5 at 30 bps: positive-symbol breadth was 2/34 in train, 31/38 in 2025 and 28/39 in 2026. This large period-to-period reversal is another reason not to accept it.
- D02 sideways H5: positive-symbol breadth 14/34 train, 14/37 validation and 13/38 test, while pooled means remained negative.
- Per-symbol counts, means, positive-symbol breadth and top-five winner contribution are included in the JSON artifact.

## Corrections and safeguards

- Initial percentile-only up/down labels could call a negative market return an "up" regime. Corrected to use the train-only 67th percentile of absolute trend strength, with sign deciding up/down.
- Added tests proving rolling regime features use only past observations.
- Added period-boundary purging so trades exiting after a split end are excluded from that period.
- Added symbol breadth and top-five winner concentration diagnostics.
- Final workflow passed tests, restored the persisted snapshot, completed the audit and uploaded the artifact.

## Data limitations

- Snapshot ends 2026-12-03. 2026 is partial and is not a blind independent test.
- Calendar coverage is incomplete: 1,122 unmapped calendar dates; weekday fallback is used for some rows. The market proxy is based on available instrument rows, so session alignment and universe composition can vary.
- Universe survivorship bias may remain; futures are not included.
- Flat transaction costs are assumptions, not measured ticker-specific execution costs. Spread, slippage, financing, borrow, dividends, corporate actions, taxes and market impact are not fully modelled.
- Trade-level averages are not portfolio CAGR or drawdown. No allocation, concurrent-capital, or executable portfolio model is claimed.
- Multiple hypotheses and horizons create multiple-testing risk.

## Decision

**No strategy accepted.** Market regime classification did not reveal a robust rule that survives train, 2025 validation and partial 2026 test after 30 bps costs. Keep this as a frozen comparison baseline only. Research only; no broker access, live orders, allocation or position sizing.
