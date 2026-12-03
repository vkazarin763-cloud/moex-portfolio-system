# E07 — Cross-Sectional Dispersion Shock-Compression Baseline

Status: **exploratory candidate only; not approved for trading**. The first audit shows one potentially interesting cell (reversal H5), but the validation/test samples and symbol breadth are too small for a robustness claim.

Workflow: [run #47214432882](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47214432882)  
Artifact: `dispersion-shock-compression-e07-v1.1` (ID `15777957444`)

## Frozen event definition

- For each union-calendar date, calculate close-to-close returns for available symbols; require at least 10.
- Cross-sectional dispersion = interquartile range (Q75−Q25) of those daily returns.
- Shock: previous eligible panel date has dispersion at or above the training-only 80th percentile.
- Compression: current dispersion is no more than 75% of prior shock dispersion and below the median of up to 20 prior eligible panel dates; at least 15 prior observations.
- Signal is known after the compression-date close.
- Rank eligible symbols by trailing 5 instrument-session close-to-close return ending at signal close; select bottom/top 20%.
- Reversal: LONG bottom quintile, SHORT top quintile. Continuation: LONG top quintile, SHORT bottom quintile.
- Enter next available instrument open; exit close after H=1/3/5/10 instrument sessions.
- Event cohorts are spaced by at least H union-calendar dates. Only cohorts with all four legs represented are retained.
- Equal-weight 50/50 long-short paired spread; assumed round-trip costs 10/20/30 bps per leg are charged as one cost per unit portfolio exposure.
- Thresholds fixed before validation/test; train through 2024-12-31, validation 2025, partial diagnostic 2026. Trades crossing split boundaries excluded.

## Data and threshold

- 39 usable equities; one additional instrument excluded for insufficient history.
- 1,247 union dates had at least 10 valid symbols; cross-section ranged 12–39, median 32.
- First panel date 2021-12-07; last panel date 2026-12-03.
- 759 training panel observations.
- Training-only q80 shock threshold: cross-sectional return IQR = 2.3802%.
- Calendar mapping remains incomplete: 1,122 unmapped calendar dates.

## Main paired-spread results at 30 bps

Mean net paired return per cohort, bps (number of cohorts in parentheses).

| Horizon | Variant | Train | 2025 | 2026 partial |
|---|---|---:|---:|---:|
| H1 | Reversal | -30.7 (49) | -15.6 (7) | -34.8 (11) |
| H1 | Continuation | -29.3 (49) | -44.4 (7) | -25.2 (11) |
| H3 | Reversal | -30.3 (44) | -5.5 (7) | +30.7 (9) |
| H3 | Continuation | -29.7 (44) | -54.5 (7) | -90.7 (9) |
| H5 | Reversal | **+13.0 (37)** | **+29.6 (6)** | **+45.2 (8)** |
| H5 | Continuation | -73.0 (37) | -89.6 (6) | -105.2 (8) |
| H10 | Reversal | +2.2 (28) | +92.9 (5) | +42.8 (5) |
| H10 | Continuation | -62.2 (28) | -152.9 (5) | -102.8 (5) |

## Interpretation

- E07 reversal H5 is the only cell with positive mean in train, 2025 and partial 2026 at 30 bps. Median paired cohort return was +3.1 / +7.7 / +64.7 bps respectively; positive cohort share 51.4% / 66.7% / 62.5%.
- However, validation has only 6 cohorts and partial 2026 only 8. At least 3-trade symbol breadth is weak: 2025 reversal long leg had 2 eligible symbols (1 positive), short leg 3 (1 positive); partial 2026 had 7 eligible per leg (3 positive long, 4 positive short). This is not enough breadth for acceptance.
- H10 reversal has positive means but negative training median (-91.1 bps); means are outlier-sensitive and samples are only 5 cohorts in each later period.
- All continuation variants are negative at H5/H10. H1 is negative for both directions in all periods. H3 reversal is negative in train and 2025; only partial 2026 turns positive.
- H5 reversal remains positive at 10/20/30 bps, but this is not a measured execution-cost estimate.

## Market-wide diagnostics

The median cross-sectional return proxy following events was negative in train and partial 2026, positive in 2025; therefore no stable market-direction conclusion. Future cross-sectional dispersion was lower than the training shock level in some periods but did not show a consistent compression/volatility outcome. H1 standard deviation is not reported (one observation cannot define realized volatility).

## Limitations

- No matched-control comparison yet. It is not established that shock-plus-compression adds information beyond ordinary cross-sectional momentum, dispersion level, market direction or volatility.
- 2025/2026 event counts are very small, especially H5/H10. Partial 2026 is not a blind independent test.
- The 2026 data ends 2026-12-03. 39-equity universe may have survivorship bias; futures excluded.
- Union-calendar dates mix instruments with potentially non-identical sessions; minimum cross-section is 10; market proxy is not official MOEX index.
- Next-open fills and flat costs are assumptions; spread, slippage, financing, borrow, dividends, corporate actions, taxes and market impact are not fully modelled.
- Multiple-hypothesis risk remains. No portfolio allocation/concurrency model; paired cohort expectancy is not portfolio CAGR or drawdown.

## Decision and next test

Do not approve E07 for trading and do not tune thresholds against these same periods. Preserve E07 reversal H5 as a **frozen research candidate** for a pre-registered matched-control audit:
1. Match each shock-compression event to shock-only dates and ordinary dates with similar trailing market volatility, market return and cross-sectional dispersion.
2. Keep the 5-session cross-sectional ranking and H5 execution rules frozen.
3. Compare the same bottom-long/top-short reversal spread, symbol breadth, cost stress and cohort medians.
4. Require broader symbol support and a new future holdout before considering any promotion.

This audit does not establish a stable 15% annualized portfolio return. Research only: no broker access, live orders, allocation or position sizing.
