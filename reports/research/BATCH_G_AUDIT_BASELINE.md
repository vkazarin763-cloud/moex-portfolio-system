# Batch G — Post-Shock Price Response Audit

Date: 2026-12-04  
Branch: `experiment/market-pattern-discovery`  
Workflow: [run #47279692631](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47279692631) — successful  
Artifact: `batch-g-audit-v1` (ID `15814114343`)  
Data: persisted daily OHLCV snapshot; no new candle download.

## Method

- 39 usable equities; one additional instrument excluded for insufficient history.
- Last candle: 2026-12-03.
- 1,122 unmapped calendar dates; weekday fallback is used. Calendar coverage incomplete.
- Invalid OHLC rows: 0; duplicate rows: 0 among included symbols.
- Downside shock: close-to-close return <= pooled training q10 = -3.8777%.
- 1,880 eligible shock windows. The following three completed instrument sessions form the observation window. Signal is known only at the third post-shock close; entry at the next instrument open.
- Horizons H1/H3/H5/H10; non-overlapping per symbol and hypothesis/horizon; trades crossing a split boundary purged.
- All feature thresholds fitted on training observations only.
- 10/20/30 bps round-trip cost stress; tables below show net returns at 30 bps.
- Train, 2025 validation, partial 2026 diagnostic. 2025 and 2026 were inspected in prior research; neither is a blind holdout.

## Frozen feature thresholds

| Feature | Train threshold(s) |
|---|---:|
| G01 recovery fraction q33 / q67 | -0.3895 / +0.3732 |
| G03 post-shock range ratio q20 / q80 | 0.7430 / 1.7810 |
| G04 bounce retracement q33 / q67 | 0.4774 / 1.0545 |
| G05 rebound deceleration q33 / q67 | -1.2094 / -0.5534 |

## Key results at H5, 30 bps net

| Hypothesis / direction | Train mean (n) | 2025 mean (n) | 2026 partial mean (n) |
|---|---:|---:|---:|
| G01 slow recovery SHORT | -15.4 (256) | +31.8 (70) | +80.9 (107) |
| G02 close sequence SHORT | +50.1 (399) | -36.9 (117) | +45.6 (169) |
| G03 range contraction SHORT | +22.4 (190) | -92.2 (39) | +111.8 (49) |
| G04 failed bounce SHORT | +0.1 (294) | +39.0 (99) | +41.7 (140) |
| G05 rebound deceleration SHORT | -97.4 (134) | -191.8 (25) | +97.3 (34) |
| G01 fast recovery LONG | -132.1 (329) | -76.5 (101) | -71.3 (112) |
| G02 close sequence LONG | -89.9 (409) | -68.5 (130) | -49.2 (147) |
| G03 range expansion LONG | -151.6 (138) | -53.3 (42) | -305.1 (42) |
| G04 strong bounce LONG | -85.5 (314) | -68.3 (81) | -83.1 (105) |
| G05 rebound acceleration LONG | -192.6 (134) | -262.2 (50) | +110.1 (43) |

## Interpretation

- No variant showed stable positive H5 mean across train, 2025 and partial 2026.
- G04 failed-bounce SHORT H5 is the least unstable H5 cell: +0.1 bps train, +39.0 bps in 2025, +41.7 bps partial 2026 at 30 bps costs. But the train result is effectively flat; this is not evidence of a robust edge.
- G01 slow-recovery SHORT, G02 close-sequence SHORT and G03 range-contraction SHORT switch signs across periods.
- G05 variants have small samples in later periods and severe period reversals.
- Several isolated positive cells at H1/H3/H10 are not stable across adjacent horizons. They should not be selected after looking across all cells.
- No candidate is promoted. No evidence of a stable 15% annualized portfolio return.

## Decision

**Batch G first screen: no approved strategies.** Do not tune thresholds or combine positive cells from this same sample. If continuing, the only defensible follow-up is a preregistered matched-control audit of G04 failed-bounce SHORT H5, and only if a separate control comparison can be constructed without changing its definition. Even a positive matched audit would remain research-only because 2025/2026 are already inspected.

## Limitations

This first screen has no matched controls, so positive event returns may reflect the underlying downside-shock environment rather than incremental information in the post-shock feature. The 2025 and partial 2026 samples are not blind holdouts; 2026 ends 2026-12-03. Flat costs are assumptions; spread, slippage, short borrow, financing, dividends, corporate actions, taxes and market impact are not fully modelled. Universe may have survivorship bias; calendar coverage incomplete; futures excluded. Trade-level expectancy is not portfolio CAGR. Research only; no broker access, live orders, capital allocation or position sizing.
