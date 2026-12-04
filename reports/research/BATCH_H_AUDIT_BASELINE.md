# Batch H — Stock/Market Interaction Audit

Date: 2026-12-04  
Branch: `experiment/market-pattern-discovery`  
Corrected successful workflow: [run #47280401927](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47280401927)  
Artifact: `batch-h-audit-v1`, ID `15814879639`  
Data: persisted daily OHLCV snapshot; no candle download.

## Method and data quality

- 39 usable equities; one additional instrument excluded for insufficient history.
- Last candle: 2026-12-03; 1,247 eligible market-proxy dates.
- 1,122 unmapped calendar dates; weekday fallback is used. Calendar coverage incomplete.
- Zero invalid OHLC rows and zero duplicates among included symbols.
- Market proxy: median of available same-day constituent returns, at least 10 names; not the official MOEX index.
- Same-day breadth and dispersion become known at close; entry next available open. Beta and market 20-session features use only observations strictly before the signal date.
- H1/H3/H5/H10; non-overlapping per symbol and hypothesis/horizon; trades crossing a split boundary purged.
- Thresholds train-only; 10/20/30 bps round-trip stress. Results below at 30 bps.
- 2025 and partial 2026 were inspected in earlier research; neither is a blind holdout.

## Train-frozen thresholds

| Feature | Threshold |
|---|---:|
| Absolute market daily return q67 | 0.9811% |
| Breadth q20 / q80 | 24.14% / 68.97% |
| Cross-sectional dispersion q80 | 2.8728% |
| Stock-market residual q10 / q90 | -1.8115% / +2.3658% |
| Trailing beta q80 | 1.4815 |

## H5 results at 30 bps net

| Hypothesis | Train mean (n) | 2025 mean (n) | 2026 partial mean (n) |
|---|---:|---:|---:|
| H01 breadth-confirmed thrust | +15.6 (2,473) | +65.1 (1,152) | -32.7 (974) |
| H02 stock/market divergence | +6.5 (1,177) | -11.0 (375) | -33.3 (413) |
| H03 prior-trend/current-breadth disagreement | -60.4 (2,202) | -158.5 (1,077) | -15.0 (975) |
| H04 dispersion shock with market direction | +22.4 (1,741) | -144.0 (260) | -87.7 (312) |
| H05 high-beta trend participation | +22.5 (794) | +18.4 (278) | -6.8 (347) |

## Selected longer-horizon observations

- H01 H10: train +53.0 bps (1,568); 2025 -34.5 (779); partial 2026 +85.6 (624). It reverses in 2025.
- H04 H3: train +53.9 bps (2,090); 2025 -142.2 (296); partial 2026 +144.7 (429). Severe regime reversal.
- H05 H10: train +84.5 bps (460); 2025 +92.6 (158); partial 2026 -49.8 (192). Reverses in the latest period.
- H02 is mostly negative in the later periods and does not show a stable edge.
- H03 was corrected before the final run. The original same-day median/breadth combination was logically impossible at extreme thresholds; the final definition uses prior 20-session market trend versus current-day breadth. It is consistently weak/negative.

## Decision

**No Batch H candidate promoted.** Positive cells change sign across periods or horizons. H01, H04 and H05 have interesting isolated results, but none is stable across train, 2025 and partial 2026. H03 is rejected. No evidence of a stable 15% annualized portfolio return.

Do not select a winning cell from the many horizon/period combinations on these same samples. Any follow-up must freeze a single candidate and compare it with matched controls; 2025/2026 remain non-blind diagnostics.

## Limitations

This is a first screen without matched controls; observed returns may reflect market exposure rather than incremental signal value. The internal median proxy is not the official MOEX index; constituent availability changes over time. Flat costs are assumptions; spread, slippage, borrow, financing, dividends, corporate actions, taxes and market impact are not fully modelled. Potential survivorship bias; calendar coverage incomplete; futures excluded. Trade-level expectancy is not portfolio CAGR. Research only: no broker access, live orders, allocation or position sizing.
