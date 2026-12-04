# E07 H5 Matched-Control Audit Baseline

Status: **no approval for trading**. The first matched-control audit is complete, including non-overlapping H5 control windows and split-boundary purging. Results are mixed and later-period samples are too small to establish a reliable incremental edge.

Workflow: [run #47251493266](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47251493266)  
Artifact: `e07-h5-matched-control-audit-v1` (ID `15801515647`)

## Frozen treatment

- Use the previously frozen E07 shock-then-compression event definition and training-only q80 threshold.
- At the compression-date close, rank equities by trailing 5-instrument-session return.
- Reversal spread: LONG bottom quintile and SHORT top quintile, equal-weighted 50/50.
- Enter at each instrument's next available open; exit at close after five instrument sessions.
- One treatment cohort per at least five union-calendar dates, following E07 H5 non-overlap rule.
- Exclude any outcome whose exit date crosses the chronological split boundary.

## Controls and matching

Two distinct control groups were compared using the identical H5 reversal spread:

1. **Shock-only:** previous panel date has dispersion at or above the frozen training q80, but the current date does not satisfy the frozen compression condition.
2. **Ordinary matched:** previous panel date is not a shock; treatment dates are excluded.

Matching uses only information known at signal close:
- trailing 20-panel-date market-proxy volatility;
- trailing 20-panel-date compounded market-proxy return;
- current cross-sectional return IQR.

Feature scales are fitted on training dates only using median and 1.4826×MAD (standard-deviation fallback). Each treatment is matched to its nearest control within the same chronological split, 1:1 without replacement, maximum standardized Euclidean distance 3.0. Control windows are also spaced by at least five union-calendar dates to avoid overlapping H5 control cohorts. Matching does not use future outcomes.

## Sample

- 39 usable equities; 1,247 panel dates; first 2021-12-07, last 2026-12-03.
- 67 raw shock-compression events; 51 non-overlapping H5 treatment dates before split-boundary purging.
- 144 shock-only control candidates; 1,016 ordinary candidates.
- After valid H5 outcomes and matching: 37 train pairs, 6 validation-2025 pairs, 8 partial-2026 pairs for each control group.
- The 2025 and 2026 matched samples are particularly small.

## Results at 30 bps round-trip cost per leg

Mean net paired-spread return (bps per cohort) and treatment-minus-control difference. Equal assumed costs cancel in the difference.

| Control group | Period | Pairs | Treatment net | Control net | Difference | Median difference | Positive differences |
|---|---|---:|---:|---:|---:|---:|---:|
| Shock-only | Train | 37 | +13.0 | -1.4 | +14.4 | -87.0 | 43.2% |
| Shock-only | 2025 | 6 | +29.6 | +0.6 | +29.0 | +3.0 | 50.0% |
| Shock-only | 2026 partial | 8 | +45.2 | -112.0 | +157.2 | +238.8 | 75.0% |
| Ordinary matched | Train | 37 | +13.0 | -34.5 | +47.5 | -3.8 | 48.6% |
| Ordinary matched | 2025 | 6 | +29.6 | +20.9 | +8.7 | +26.7 | 50.0% |
| Ordinary matched | 2026 partial | 8 | +45.2 | -55.3 | +100.5 | +90.0 | 75.0% |

## Interpretation

- Against **shock-only** controls, treatment mean is positive in all three splits, but the training median paired difference is strongly negative (-87 bps), validation has only six pairs, and the large partial-2026 difference is based on eight pairs. The apparent advantage is highly unstable and sensitive to individual cohorts.
- Against **ordinary matched** controls, the mean incremental difference is +47.5 bps in train, only +8.7 bps in 2025, and +100.5 bps in partial 2026. The training median difference is slightly negative (-3.8 bps), and validation is effectively inconclusive with six pairs.
- Treatment's absolute mean after assumed 30 bps cost is +13.0 / +29.6 / +45.2 bps in train / 2025 / partial 2026. But the matched ordinary control is also positive in 2025 (+20.9 bps), and the later samples are too small to infer an enduring advantage.
- The evidence does **not** establish that the compression event itself adds a robust, repeatable edge. It is not proof of a 15% annualized portfolio return.

## Decision

**Do not promote E07 H5 to a strategy.** Keep it as a frozen research hypothesis only. Do not tune event thresholds or matching parameters against these same samples.

A stronger follow-up would require a materially larger future holdout, pre-registered matching rules, and broader symbol support. A causal interpretation is not justified: matching is observational and unmeasured confounding remains.

## Limitations

- Only 6 matched validation pairs and 8 partial-2026 pairs per control group.
- Greedy nearest-neighbour matching can be sensitive to candidate ordering; no randomization or causal identification.
- Market proxy is the median of available equities, not official MOEX index; membership varies.
- 39-equity universe may have survivorship bias; futures excluded.
- Union-calendar session alignment and calendar mapping are incomplete (1,122 unmapped calendar dates).
- Next-open fills and flat costs are assumptions; spread, slippage, financing, borrow, dividends, corporate actions, taxes and market impact are not fully modelled.
- No portfolio allocation/concurrency model; paired cohort expectancy is not portfolio CAGR or drawdown.
- Research only: no broker access, live orders, capital allocation or position sizing.
