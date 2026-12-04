# E03 Failed Overnight Gap Acceptance — baseline (2026-12-04)

## Decision

**Reject E03 as a tradable strategy in its current form. Do not promote it into the frozen candidate pool.** Delayed next-session-open execution does not produce consistent after-cost returns across 2025 and partial 2026. A positive H1 result in partial 2026 is not enough: the same H1 cells are negative in 2025, and H3/H5 are consistently weak or negative.

This is a research falsification result, not a portfolio performance claim and not evidence for the 15% annualized target.

## Frozen test design

- Universe: persisted daily OHLCV snapshot, 39 usable equities; futures excluded.
- Data: last stored candle 2026-12-03; 1,122 unmapped calendar dates remain.
- Large gap: absolute open / previous instrument-session close - 1 at or above the training-only q80 threshold.
- Frozen threshold: **0.9150%**, estimated from 19,791 training observations through 2024-12-31.
- 50% rejection: by the close, at least half the opening gap has been retraced toward the previous close.
- Strict rejection: by the close, price has crossed back through the previous close.
- Direction: fade the gap — SHORT a rejected up-gap, LONG a rejected down-gap.
- Control: large gap that has retraced less than 50% by the close; ordinary-gap controls are diagnostic and **not matched** for gap size, volatility, symbol or date.
- Timing: signal is known only after the gap-day close; enter at the next available instrument-session open; exit at close after H=1/3/5 instrument sessions. No same-day opening fill is assumed.
- One active event stream per symbol and horizon; skip new gap events while a prior trade is open.
- Cost stress: assumed round-trip 10/20/30 bps per trade. These are assumptions, not measured execution costs.

## Results at 30 bps round-trip

Mean net return in basis points; sample size in parentheses.

| Rejection definition | Horizon | Train | 2025 validation | 2026 partial |
|---|---:|---:|---:|---:|
| 50% retracement | H1 | +2.6 (1,810) | -13.7 (458) | +8.2 (296) |
| 50% retracement | H3 | -8.0 (1,014) | -55.7 (273) | -56.9 (165) |
| 50% retracement | H5 | +2.6 (792) | -85.3 (221) | -49.4 (136) |
| Crossed previous close | H1 | +3.3 (1,266) | -14.2 (308) | +26.3 (213) |
| Crossed previous close | H3 | -12.4 (744) | -53.1 (201) | -62.8 (122) |
| Crossed previous close | H5 | -11.1 (576) | -73.8 (160) | -61.2 (107) |

The ordinary-gap controls are not better evidence for the hypothesis:
- H1 controls: -5.0 bps in 2025 and -23.5 bps in partial 2026.
- H3 controls: -25.9 bps in 2025 and -14.2 bps in partial 2026 for the 50% definition; strict-cross controls are -19.8 / -27.0 bps.
- H5 controls: -25.2 bps in 2025 and -22.4 bps in partial 2026 for the 50% definition; strict-cross controls are -23.1 / -42.4 bps.

Even where the rejected-gap fade is less negative or positive relative to the ordinary-gap diagnostic, absolute results are not stable across periods. This difference is not a causal or matched-control estimate.

## Cost stress

H1 is the only horizon with a positive partial-2026 mean:
- 50% retracement: 2025 +6.3 / -3.7 / -13.7 bps at 10/20/30 bps costs; partial 2026 +28.2 / +18.2 / +8.2.
- Crossed previous close: 2025 +5.8 / -4.2 / -14.2; partial 2026 +46.3 / +36.3 / +26.3.

For H3 and H5, both definitions are negative in both 2025 and partial 2026 at 10/20/30 bps. The H1 period reversal is enough to prevent promotion.

## Interpretation and limitations

1. **The main execution correction matters:** entering only at the next open removes the invalid same-day opening-price assumption. No same-day opening fill is used here.
2. H1 has a period-dependent result: positive only in partial 2026, negative in 2025 at 30 bps.
3. H3/H5 fade trades lose money in both later periods, under both rejection definitions.
4. Ordinary-gap controls are unpaired diagnostic comparisons; differences may reflect gap-size, volatility, instrument and time composition.
5. The 2026 partial period ends 2026-12-03 and is not an untouched future holdout. The hypothesis was selected after broad exploration, so multiple-testing/selection bias remains.
6. Daily OHLC cannot model opening-auction liquidity, intraday path, exact fills or next-open slippage. Short borrow/availability, financing, dividends, corporate actions, taxes, spread and market impact are not fully modelled.
7. Calendar mapping is incomplete. The 39-equity universe may have survivorship bias.
8. Trade expectancy is not portfolio CAGR; no allocation, concurrency or capital model was tested.

## Reproducibility

- Script: `scripts/failed_gap_acceptance_e03.py`
- Tests: `tests/test_failed_gap_acceptance_e03.py`
- Workflow: `.github/workflows/failed-gap-acceptance-e03.yml`
- Successful run: [#47255085212](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47255085212)
- Artifact: `failed-gap-acceptance-e03-v1` (ID 15801744186)
- Existing persisted market-data release restored; no candle download.
- Research branch only: `experiment/market-pattern-discovery`; `main` unchanged.

**Final status: E03 tested and rejected in current form. No strategy approval and no evidence of a stable 15% annualized portfolio.**
