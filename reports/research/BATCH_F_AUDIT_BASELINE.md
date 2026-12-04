# Batch F — Cross-sectional residual and risk-asymmetry audit

Branch: `experiment/market-pattern-discovery`  
Workflow: [run #47257503434](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47257503434) — successful  
Artifact: `batch-f-audit-v1` (ID `15804186740`)  
Data: existing persisted daily OHLCV snapshot; no candle download.

## Scope and protocol

- 39 usable equities; one additional symbol excluded for insufficient history.
- All available instruments end on 2026-12-03.
- 1,122 unmapped calendar dates; fallback weekday mapping is used. Calendar coverage is incomplete.
- Market proxy: median return of available equities per date, requiring at least 10 symbols; it is not the official MOEX index.
- Signal at close; next available instrument open entry; close exit after H1/H3/H5/H10 sessions.
- One active trade per symbol and hypothesis/horizon; overlapping events ignored.
- Round-trip cost stress: 10/20/30 bps. Tables below show 30 bps net.
- Thresholds fitted on training observations only. Training results are in-sample diagnostics, not independent evidence.
- 2025 and partial 2026 were inspected in prior research; 2026 is not a blind holdout.

## Frozen definitions

- **F01 residual shock:** rolling past-only 60-session beta to market proxy (minimum 40 paired observations); fade residual return beyond pooled train q10/q90.
- **F02 correlation shock:** average pairwise 20-session correlation above train q80; event study of next-five-observation change in correlation and cross-sectional dispersion; no P&L.
- **F03 semivariance imbalance:** downside/upside semivariance ratio above train q80, combined with daily return shock below train q10 or above train q90. Continue and reverse directions tested separately.
- **F04 market-move concentration:** top-three absolute constituent returns' share of total absolute cross-sectional return above train q80; trade constituent basket in market-proxy direction.
- **F05 residual trend efficiency:** 10-session residual-return efficiency above train q80 and cumulative residual return outside train q33/q67; continuation.

## Trade results at 30 bps net (mean / median bps)

| Horizon | Variant | Train n; mean / median | 2025 n; mean / median | 2026 partial n; mean / median |
|---:|---|---:|---:|---:|
| H1 | F01 residual shock | 1,280; -20.4 / -20.0 | 984; -10.5 / -9.3 | 1,131; -30.1 / -30.0 |
| H3 | F01 residual shock | 1,004; -30.2 / -22.0 | 760; -9.6 / +6.7 | 810; -54.1 / -30.0 |
| H5 | F01 residual shock | 834; -32.4 / -26.0 | 621; -20.3 / +6.0 | 653; -37.1 / -61.9 |
| H10 | F01 residual shock | 602; -34.0 / -30.0 | 443; -32.1 / -33.2 | 438; +18.5 / +13.6 |
| H1 | F03 downshock continuation SHORT | 650; -28.0 / -4.2 | 244; -66.1 / -60.7 | 302; +34.1 / +34.1 |
| H3 | F03 downshock continuation SHORT | 530; -21.3 / -10.8 | 188; +9.8 / -3.5 | 232; +76.2 / +80.8 |
| H5 | F03 downshock continuation SHORT | 456; +1.8 / +31.1 | 167; +54.5 / +66.7 | 206; +46.2 / +80.6 |
| H10 | F03 downshock continuation SHORT | 358; -93.0 / -58.6 | 136; +48.0 / +83.4 | 149; +72.8 / +280.5 |
| H1 | F03 downshock reversal LONG | 650; -28.0 / +4.2 | 244; +6.1 / +0.7 | 302; -94.1 / -94.1 |
| H3 | F03 downshock reversal LONG | 530; -21.3 / +10.8 | 188; -69.8 / -56.5 | 232; -136.2 / -140.8 |
| H5 | F03 downshock reversal LONG | 456; +1.8 / -31.1 | 167; -114.5 / -126.7 | 206; -106.2 / -140.6 |
| H10 | F03 downshock reversal LONG | 358; -93.0 / +58.6 | 136; -108.0 / -143.4 | 149; -132.8 / -340.5 |
| H1 | F03 upshock continuation LONG | 263; -17.5 / -3.3 | 69; -97.8 / -143.1 | 79; -48.0 / -105.8 |
| H3 | F03 upshock continuation LONG | 232; -116.9 / +119.8 | 61; -96.3 / -100.6 | 73; -173.4 / -175.1 |
| H5 | F03 upshock continuation LONG | 204; -87.5 / +90.8 | 60; -5.9 / 0.0 | 63; -202.0 / -292.7 |
| H10 | F03 upshock continuation LONG | 176; -89.7 / +113.7 | 55; +55.0 / +142.8 | 49; -238.3 / -308.6 |
| H1 | F03 upshock reversal SHORT | 263; -17.5 / +3.3 | 69; +37.8 / +83.1 | 79; -12.0 / +45.8 |
| H3 | F03 upshock reversal SHORT | 232; -116.9 / -119.8 | 61; +36.3 / +40.6 | 73; +113.4 / +115.1 |
| H5 | F03 upshock reversal SHORT | 204; -87.5 / -90.8 | 60; -54.1 / -60.0 | 63; +142.0 / +232.7 |
| H10 | F03 upshock reversal SHORT | 176; -89.7 / -113.7 | 55; -115.0 / -202.8 | 49; +178.3 / +248.6 |
| H1 | F04 market-move concentration | 3,119; -37.8 / -41.7 | 255; -81.1 / -89.4 | 350; -25.2 / -36.2 |
| H3 | F04 market-move concentration | 2,182; -17.1 / -40.3 | 183; +89.5 / +31.4 | 233; -39.5 / -18.6 |
| H5 | F04 market-move concentration | 1,777; +28.5 / -30.0 | 183; +34.5 / -30.0 | 194; -0.6 / -59.0 |
| H10 | F04 market-move concentration | 1,290; +28.1 / -13.5 | 183; +5.7 / -140.7 | 194; -385.2 / -162.0 |
| H1 | F05 residual trend efficiency | 1,543; -34.2 / -30.0 | 867; -46.4 / -42.2 | 1,052; -36.6 / -39.3 |
| H3 | F05 residual trend efficiency | 1,266; -41.8 / -35.2 | 567; -64.0 / -60.7 | 678; -32.2 / -33.4 |
| H5 | F05 residual trend efficiency | 1,058; -39.6 / -32.5 | 442; -60.1 / -73.5 | 535; -48.0 / -55.4 |
| H10 | F05 residual trend efficiency | 829; -43.2 / -37.0 | 328; -31.3 / -47.5 | 376; -111.2 / -77.8 |

## F02 correlation event study

Next five available correlation observations after high-correlation events:

| Period | Events | Event mean Δ correlation | Unconditional mean Δ correlation | Event median Δ correlation |
|---|---:|---:|---:|---:|
| Train | 143 | -0.0317 | +0.0023 | -0.0158 |
| 2025 | 66 | -0.0304 | -0.0037 | -0.0207 |
| 2026 partial | 55 | -0.0073 | +0.0026 | +0.0039 |

High-correlation events were followed by a larger average correlation decline than the unconditional reference in train and 2025, but this difference weakened in partial 2026. This is a descriptive event study, not a causal or tradable edge. Dispersion also tended to decline after events; matching on volatility and constituent composition remains necessary.

## Interpretation

- **F01:** rejected as a general residual-shock fade. Mostly negative means across later periods; isolated H10 2026 positive does not offset earlier losses.
- **F02:** interesting dependence-structure observation, but not a trading strategy and not yet matched for volatility / constituent composition.
- **F03 downshock continuation SHORT:** only plausible follow-up candidate is H5. At 30 bps, mean net was +1.8 bps in train, +54.5 in 2025 and +46.2 in partial 2026; medians +31.1, +66.7 and +80.6. At 10/20/30 bps, means were train +21.8/+11.8/+1.8, 2025 +74.5/+64.5/+54.5, partial 2026 +66.2/+56.2/+46.2. Positive-symbol breadth among symbols with >=3 trades: 15/34 train, 17/29 in 2025, 19/36 in partial 2026. This is a **frozen research candidate only**, not a promoted strategy: training expectancy is nearly flat at 30 bps, no matched-control audit has been run, and the periods have been inspected before.
- **F03 upshock reversal SHORT:** positive H3 in 2025 and partial 2026, but strongly negative train; other horizons reverse sign and samples are small. Do not promote.
- **F04:** H3 positive in 2025 but negative in partial 2026; H10 partial 2026 sharply negative. Reject.
- **F05:** negative means across all later periods and horizons. Reject.

## Decision

No strategy is approved. No evidence of a stable 15% annualized portfolio return. **Only F03 downshock continuation SHORT H5 merits a separate matched-control audit**, with frozen definition and no parameter tuning. F02 can be retained as a market-structure observation, not a signal.

## Limitations

2025 and partial 2026 are not blind holdouts; 2026 ends 2026-12-03. No matched controls for tradeable F variants yet. Flat costs are assumptions; spread, slippage, borrow, financing, dividends, corporate actions, taxes and market impact are not fully modelled. Universe may have survivorship bias; calendar coverage incomplete; futures excluded. Trade-level expectancy is not portfolio CAGR. Research only: no broker access, live orders, capital allocation or position sizing.
