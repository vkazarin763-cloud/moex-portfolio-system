# E08 Flat-Continuation H5 — matched-control audit

Date: 2026-12-04  
Workflow: [#47255516550](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47255516550)  
Artifact: e08-h5-matched-control-v1  
Branch: `experiment/market-pattern-discovery`  
Status: **not promoted; incremental edge fails in both later periods.**

## Frozen treatment

- Original E08 definition unchanged: three consecutive instrument sessions with CLV >= +0.50 or <= -0.50.
- Use only the flat cumulative-return bucket defined by the original train-only q33/q67 thresholds.
- H5 continuation direction follows the sign of CLV.
- Signal after the third close; entry at next instrument-session open; exit at the same H5 convention used by the frozen E08 baseline.
- Costs: assumed round-trip 10/20/30 bps.

## Matched control protocol

- One control per treatment, same instrument and same train-defined flat cumulative-return bucket.
- Control must not be an E08 persistence event.
- Match on three-session cumulative return, trailing 20-session instrument volatility, 20-session market-proxy trend and volatility.
- Market proxy: median available symbol return, requiring at least 10 symbols; not the official MOEX index.
- Feature scales fitted on training observations only.
- Greedy chronological matching, without replacement; same train/2025/partial-2026 split; controls within 60 instrument sessions; maximum standardized Euclidean distance 3.0.
- Control outcome windows are non-overlapping. Matching uses features only, never future trade returns.
- Paired incremental return = treatment signed return minus control signed return. Same round-trip cost applies to both, so costs cancel in the paired difference.

## Sample

- 339 eligible frozen E08 flat-continuation H5 treatment events.
- 331 matched pairs total: 180 train, 79 in 2025, 72 in partial 2026.
- Existing persisted daily snapshot only; no candle download.
- 39 usable equities; last stored candle 2026-12-03; 1,122 calendar dates unmapped.

## Results at 30 bps round-trip

Mean/median net return per trade, and paired incremental mean/median (bps).

| Period | Pairs | Treatment mean / median | Control mean / median | Incremental mean / median | Positive paired differences |
|---|---:|---:|---:|---:|---:|
| Train | 180 | +63.6 / +30.3 | -62.0 / +21.6 | +125.6 / +26.1 | 55.0% |
| 2025 | 79 | +15.8 / +23.9 | +23.0 / +7.7 | -7.2 / -9.2 | 49.4% |
| 2026 partial | 72 | +115.7 / +38.3 | +146.4 / +49.4 | -30.7 / -20.9 | 43.1% |

### Cost sensitivity of paired incremental mean

| Period | 10 bps | 20 bps | 30 bps |
|---|---:|---:|---:|
| Train | +125.6 | +125.6 | +125.6 |
| 2025 | -7.2 | -7.2 | -7.2 |
| 2026 partial | -30.7 | -30.7 | -30.7 |

Cost cancels because both legs use identical assumed costs; this does not mean costs are irrelevant to absolute profitability.

### Breadth and concentration

- 2025: 8 of 17 symbols with at least two pairs have positive incremental mean.
- Partial 2026: 7 of 16 such symbols are positive.
- Top five positive paired differences account for 34.6% of positive paired differences in 2025 and 48.8% in partial 2026.
- Train incremental mean is outlier-sensitive: top five positive differences account for 42.7% of positive paired differences.

## Decision

**Do not promote E08 flat-continuation H5.** It does not show incremental advantage over matched ordinary flat-return windows in either later period. In 2025 the matched control beats E08 by 7.2 bps per pair on average; in partial 2026 the control beats it by 30.7 bps. The positive training-period difference is not enough to override this failure, especially with outlier concentration and the previously inspected validation/test periods.

This is an observational diagnostic, not a causal estimate. Matching cannot remove unobserved confounders. 2025 and partial 2026 are not blind holdouts; 2026 ends 2026-12-03. Calendar mapping is incomplete, and daily OHLC cannot validate exact next-open fills. Survivorship, corporate actions, spread, borrow, financing, taxes and market impact remain limitations.

No portfolio CAGR or 15% annualized claim is supported. E08 remains a frozen research hypothesis, not an approved strategy.

## Reproducibility

- Script: `scripts/e08_h5_matched_control.py`
- Tests: `tests/test_e08_h5_matched_control.py`
- Workflow: `.github/workflows/e08-h5-matched-control.yml`
- Successful run: [#47255516550](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47255516550)
- All unit tests, compile, snapshot restore, audit and artifact upload passed.
