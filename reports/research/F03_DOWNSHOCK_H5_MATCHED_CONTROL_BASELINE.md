# F03 Downside-Shock SHORT H5 — Matched-Control Audit

Branch: `experiment/market-pattern-discovery`  
Workflow: [run #47279192937](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47279192937) — successful  
Artifact: `f03-downshock-h5-matched-control-v1` (ID `15814253634`)  
Data: existing persisted daily OHLCV snapshot; no candle download.

## Frozen definitions

- Treatment: trailing 20-session downside/upside semivariance ratio >= training q80 (2.0481) AND event-day return <= pooled training q10 (-2.6953%).
- Direction: SHORT.
- Signal at close; entry next available instrument open; exit at close after H5 instrument sessions.
- Control: same instrument and same split; same high-semivariance-imbalance state, but event-day return above the train-fitted downside-shock q10. This tests whether crossing the additional downside-shock threshold adds value beyond the volatility-asymmetry state.
- Matching features: semivariance ratio, event-day return, trailing 20-session volatility, market-proxy 20-session trend and volatility.
- Greedy chronological one-to-one matching without replacement; controls' H5 outcomes non-overlapping per symbol; same period; control exit remains inside period; 60-session maximum date distance; train-only feature scales; maximum standardized Euclidean distance 3.0.
- Costs: round-trip 10/20/30/50 bps. Treatment and control both SHORT, so equal costs cancel from paired incremental difference.

## Data

- 39 usable equities; one excluded for insufficient history.
- Last candle: 2026-12-03.
- 876 eligible treatment events; 669 matched pairs; 76.4% match coverage; 207 unmatched.
- Split pairs: 345 train, 153 validation 2025, 171 partial 2026.
- Calendar coverage incomplete: 1,122 unmapped dates; weekday fallback is used. No invalid OHLC rows or duplicates in the audited universe.

## Results at 30 bps net

| Period | Matched pairs | Treatment mean | Control mean | Incremental mean | Incremental median | Positive paired differences |
|---|---:|---:|---:|---:|---:|---:|
| Train | 345 | +36.0 bps | -46.7 bps | +82.6 bps | +55.2 bps | 53.6% |
| 2025 | 153 | +33.2 bps | -24.2 bps | +57.4 bps | +88.9 bps | 52.9% |
| 2026 partial | 171 | +97.0 bps | +124.9 bps | -27.9 bps | -51.3 bps | 45.0% |

### Cost stress — paired incremental mean

| Period | 10 bps | 20 bps | 30 bps | 50 bps |
|---|---:|---:|---:|---:|
| Train | +82.6 | +82.6 | +82.6 | +82.6 |
| 2025 | +57.4 | +57.4 | +57.4 | +57.4 |
| 2026 partial | -27.9 | -27.9 | -27.9 | -27.9 |

The paired difference is unchanged by equal per-trade costs because both legs are SHORT and have the same cost assumption. Absolute net returns still deteriorate as costs rise.

## Interpretation and decision

- In train and 2025, treatment outperformed matched controls by +82.6 and +57.4 bps on average.
- In partial 2026, treatment underperformed matched controls by 27.9 bps; the control's mean net return was +124.9 bps versus +97.0 bps for treatment.
- Positive paired differences were only 53.6%, 52.9%, and 45.0% respectively. The sign of incremental edge reversed in the most recent period.
- **F03 H5 SHORT is not promoted.** The extra downside-shock condition has not shown stable incremental value. Keep it as a rejected/unstable research finding, not a portfolio candidate.
- No evidence of a stable 15% annualized portfolio return.

## Limitations

2025 and partial 2026 were inspected in earlier research; 2026 ends 2026-12-03 and is not a blind holdout. Matching is observational, not causal. The control deliberately shares the high semivariance-imbalance state but does not cross the downside-shock threshold; other unobserved differences may remain. Flat costs are assumptions; spread, slippage, short borrow, financing, dividends, corporate actions, taxes and market impact are not fully modelled. Universe may have survivorship bias; calendar coverage incomplete; futures excluded. Trade-level expectancy is not portfolio CAGR. Research only: no broker access, no live orders, no capital allocation or position sizing.
