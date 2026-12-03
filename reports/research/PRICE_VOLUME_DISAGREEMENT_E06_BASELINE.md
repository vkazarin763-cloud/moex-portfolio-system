# E06 — Price-Volume Disagreement Audit Baseline

Status: **rejected as a robust strategy in the tested form**. Frozen exploratory result; not approved for trading.

Workflow: [run #47213656090](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47213656090)  
Artifact: `price-volume-disagreement-e06-v1` (ID `15777573565`)

## Frozen event definition

- Current daily volume must be at least 1.5x the median of the previous 20 valid positive-volume bars (at least 15 valid values).
- Current high-low range must be no more than 1.2x the median high-low range of the previous 20 bars (at least 15 valid ranges).
- Close-location value: CLV = (2×close − high − low)/(high − low); require |CLV| >= 1/3.
- Acceptance: CLV sign agrees with close-to-close return sign; trade in the return direction.
- Absorption: CLV sign opposes close-to-close return sign; trade opposite the close-to-close return.
- Signal after close; entry next available instrument open; exit at close after H=1/3/5/10 instrument sessions.
- One active trade per symbol, variant and horizon; overlapping signals skipped.
- Costs: assumed round-trip 10/20/30 bps. Main table below uses 30 bps.
- Train through 2024-12-31; 2025 validation; 2026 partial diagnostic. Trades crossing split boundaries excluded.
- Thresholds fixed before inspecting validation/test; no tuning performed.

## Results at 30 bps

Mean net return per trade, bps (trade count in parentheses).

| Variant | Horizon | Train | 2025 | 2026 partial |
|---|---:|---:|---:|---:|
| Acceptance | H1 | -27.3 (608) | -3.1 (245) | -28.8 (221) |
| Acceptance | H3 | -12.7 (545) | -24.2 (221) | -25.4 (199) |
| Acceptance | H5 | -27.2 (502) | -36.0 (203) | -29.2 (177) |
| Acceptance | H10 | -84.3 (446) | -49.9 (173) | +0.7 (158) |
| Absorption | H1 | -28.1 (168) | -10.5 (56) | -29.9 (58) |
| Absorption | H3 | -55.6 (164) | -6.7 (54) | -15.2 (56) |
| Absorption | H5 | -14.0 (159) | +36.3 (51) | -40.7 (56) |
| Absorption | H10 | -2.5 (144) | +88.9 (48) | -34.4 (53) |

## Robustness and breadth

- Acceptance: mean is negative in every period for H1/H3/H5. H10 is negative in train and 2025; partial 2026 mean is nearly flat (+0.7 bps) while its median is -83.0 bps.
- Absorption: H5/H10 look positive in 2025 only, then turn negative in partial 2026. These 2025 results are concentrated: only one symbol had at least five H5 trades, and no symbol met that threshold for H10. In 2026 no symbol reached five absorption trades at H5/H10.
- At H1, absorption symbol breadth is also weak: 2025 only one symbol had at least five trades; 2026 none.
- No variant/horizon has stable positive mean across train, validation and partial test. Occasional positive 2025 means are not broad or persistent.

## Data quality

- 39 usable equities; one additional instrument excluded for insufficient history.
- Snapshot ends 2026-12-03.
- Positive volume rows: 41,436; zero/negative volume rows: 0; missing/invalid volume rows: 0.
- Per-instrument loader audit: zero invalid bars and zero duplicates.
- Calendar coverage incomplete: 1,122 unmapped calendar dates; weekday fallback is used where needed.

## Limitations

- This event family overlaps conceptually with earlier B03/B04 volume work; this version explicitly requires ordinary range and classifies agreement/disagreement between close location and close-to-close return.
- No matched-control adjustment; volume, volatility and liquidity effects may confound results.
- 2026 is partial and is not a blind independent test. Multiple-testing risk remains.
- Next-open fills are assumed; daily bars cannot validate opening execution.
- Flat costs are assumptions; spread, slippage, financing, borrow, dividends, corporate actions, taxes and market impact are not fully modelled.
- 39-equity universe may have survivorship bias; futures excluded.
- Trade expectancy is not portfolio CAGR/drawdown. No allocation, concurrency or capital-constraint model was used.

## Decision

Reject E06 in its current form. Do not tune thresholds against these same periods. A future revisit would need a pre-registered matched-control test, symbol breadth requirements and a genuinely new holdout. This audit provides no evidence of a stable 15% annualized portfolio return.

Research only: no broker access, live orders, allocation or position sizing.
