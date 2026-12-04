# Deferred Hypotheses A03–A05 / D01–D03 — first frozen audit

Branch: `experiment/market-pattern-discovery`  
Workflow: [run #47256333791](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47256333791) — success  
Artifact: `deferred-hypotheses-audit-a03-a05-d01-d03-v1` (ID `15805550094`)  
Data: persisted daily OHLCV snapshot; no candle download.

## Scope and thresholds

- 39 usable equities; snapshot ends 2026-12-03.
- 1,122 unmapped calendar dates; calendar coverage incomplete.
- Horizons H1/H3/H5/H10; signal at close, entry next available open, exit after H instrument sessions.
- One active trade per symbol/hypothesis/horizon; overlapping events ignored; trades crossing period end are purged.
- Round-trip costs stressed at 10/20/30 bps; results below show 30 bps net.
- Train-only thresholds: contraction ratio q33 = 0.7757; shock ratio q90 = 2.1955; absolute 20-session return q67 = 10.20%.

## Frozen definitions

- **A03 support/resistance rejection:** second test of prior 20-session low/high within 0.25 of trailing median true range; close in outer 40% of bar. Support rejection LONG; resistance rejection SHORT.
- **A04 partial gap fill:** not testable with daily OHLC because intraday ordering of gap fill and rejection is unknown. Requires intraday bars; no proxy result claimed.
- **A05 run exhaustion/continuation:** three consecutive same-sign daily returns and close in outer 20% of bar; both continuation and reversal directions tested.
- **D01 contraction after directional move:** five-session move followed by range/close ratio at or below training q33 of ratio to trailing 20-session median range; trade in prior move direction.
- **D02 volatility shock then failed extension:** previous bar true-range ratio at/above training q90; confirmation bar fails to extend shock extreme and closes back against shock; trade reversal.
- **D03 regime interaction:** stratify A03/A05 outcomes by absolute trailing 20-session return; trend if at/above training q67, otherwise sideways. Diagnostic stratification, not a separately optimized signal.

## Results at 30 bps net (mean / median, bps)

| Horizon | Hypothesis | Train (n; mean / median) | 2025 (n; mean / median) | 2026 partial (n; mean / median) |
|---:|---|---:|---:|---:|
| H1 | A03 resistance rejection | 445; -20.1 / -24.0 | 219; -42.5 / -53.6 | 176; -10.4 / -8.4 |
| H1 | A03 support rejection | 441; -57.3 / -67.4 | 224; -81.7 / -97.0 | 296; -33.8 / -50.6 |
| H1 | A05 continuation | 1494; -30.5 / -32.1 | 692; -58.6 / -56.0 | 644; -8.9 / -18.0 |
| H1 | A05 exhaustion | 1494; -29.5 / -27.9 | 692; -1.4 / -4.0 | 644; -51.1 / -42.0 |
| H1 | D01 contraction continuation | 4900; -18.8 / -24.3 | 2129; -21.7 / -28.9 | 1911; -8.4 / -23.7 |
| H1 | D02 failed extension reversal | 750; -100.8 / -46.7 | 174; -49.6 / -54.6 | 217; -24.7 / -23.2 |
| H3 | A03 resistance rejection | 395; -65.5 / -30.0 | 188; -28.1 / -9.3 | 159; -34.7 / -18.7 |
| H3 | A03 support rejection | 392; -60.0 / -81.0 | 189; -156.3 / -123.7 | 259; -79.0 / -71.3 |
| H3 | A05 continuation | 1303; +1.0 / -13.7 | 599; -50.0 / -42.2 | 556; +2.7 / +2.5 |
| H3 | A05 exhaustion | 1303; -61.0 / -46.3 | 599; -10.0 / -17.8 | 556; -62.7 / -62.5 |
| H3 | D01 contraction continuation | 3181; -1.2 / -13.4 | 1394; -22.6 / -51.3 | 1254; -0.4 / -16.5 |
| H3 | D02 failed extension reversal | 658; -176.8 / -54.5 | 151; -6.0 / +2.1 | 199; -21.3 / -25.3 |
| H5 | A03 resistance rejection | 349; -63.8 / -9.3 | 167; -92.9 / -41.4 | 140; -63.7 / -11.0 |
| H5 | A03 support rejection | 367; +9.4 / -75.7 | 161; -134.8 / -93.2 | 235; -25.4 / -95.8 |
| H5 | A05 continuation | 1179; +0.3 / -3.4 | 544; -45.7 / -82.9 | 493; +38.9 / +30.0 |
| H5 | A05 exhaustion | 1179; -60.3 / -56.6 | 544; -14.3 / +22.9 | 493; -98.9 / -90.0 |
| H5 | D01 contraction continuation | 2417; +2.2 / -2.9 | 1033; -24.6 / -33.9 | 971; +53.0 / +6.0 |
| H5 | D02 failed extension reversal | 598; -182.8 / -61.5 | 144; -40.6 / -27.4 | 190; -37.9 / -26.3 |
| H10 | A03 resistance rejection | 301; -85.2 / +17.4 | 138; -202.3 / -125.7 | 121; -91.9 / +0.9 |
| H10 | A03 support rejection | 320; +20.5 / +5.0 | 135; -279.3 / -267.6 | 186; +33.4 / -116.2 |
| H10 | A05 continuation | 912; -25.9 / -1.8 | 395; -82.3 / -95.2 | 380; +72.5 / +63.2 |
| H10 | A05 exhaustion | 912; -34.1 / -58.2 | 395; +22.3 / +35.2 | 380; -132.5 / -123.2 |
| H10 | D01 contraction continuation | 1520; +5.2 / +9.4 | 650; -29.4 / -1.2 | 604; +29.8 / +37.5 |
| H10 | D02 failed extension reversal | 515; -184.4 / -72.5 | 130; +96.2 / +118.9 | 156; -133.4 / -46.1 |

## Interpretation and decision

- **A03:** both support and resistance rejection are negative in both later periods at all horizons. Reject.
- **A05 continuation/exhaustion:** apparent positive cells switch by period; medians often disagree with means. Reject both variants.
- **D01:** 2025 is negative across all horizons; H5/H10 partial-2026 positives do not confirm it. Reject.
- **D02:** mostly negative. H10 changes from +96.2 bps in 2025 to -133.4 bps in partial 2026. Reject.
- **D03:** regime stratification did not isolate a stable cell across train, 2025 and partial 2026. No promotion.
- **A04:** deferred, not failed; needs intraday data to test its actual premise.

**No candidate promoted.** No evidence of a stable 15% annualized portfolio return. This is a first screening audit, not matched-control confirmation. 2025 and partial 2026 were previously inspected; 2026 ends 2026-12-03 and is not a blind holdout.

## Limitations

Flat costs are assumptions, not measured ticker-specific execution costs. Spread, slippage, financing, borrow, dividends, corporate actions, taxes and market impact are not fully modelled. Universe may have survivorship bias; calendar coverage is incomplete; futures are excluded. Trade expectancy is not portfolio CAGR/drawdown; no allocation or simultaneous-capital model. Multiple-testing and post-hoc selection risk remain.

Research only: no broker access, live orders, capital allocation or position sizing.
