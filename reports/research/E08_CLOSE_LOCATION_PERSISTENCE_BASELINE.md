# E08 — Multi-session close-location persistence baseline

Date: 2026-12-04  
Workflow: [#47251868590](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47251868590)  
Artifact: close-location-persistence-e08-v1  
Branch: experiment/market-pattern-discovery  
Status: exploratory; no strategy approval.

## Frozen definition

- Daily close-location value: CLV = (2*close - high - low)/(high - low); zero-range/invalid bars excluded.
- Event: three consecutive instrument sessions with CLV >= +0.50 or <= -0.50.
- Price-path buckets: cumulative close return over those three sessions classified as falling / flat / rising using q33/q67 fitted only on train through 2024-12-31.
- Train-only thresholds: q33 = -3.6189%; q67 = +0.8757%; 784 training events.
- Continuation follows the CLV sign; reversal takes the opposite direction.
- Signal after third close; entry next available open; exit close after H=1/3/5/10 instrument sessions.
- One active event per symbol/horizon; assumed round-trip costs 10/20/30 bps.

## Data and execution

- 39 usable equities; one excluded for insufficient history.
- 1,434 events; last stored candle 2026-12-03.
- Per-instrument invalid OHLC bars and duplicates: zero in the stored snapshot.
- Calendar coverage incomplete: 1,122 unmapped dates use weekday fallback where applicable; this is not full MOEX-session verification.
- Existing persisted daily snapshot restored; no candle download.
- All five unit tests, compile, snapshot restore, audit and artifact upload passed.
- Entry at next open and flat costs are assumptions; daily OHLC cannot validate actual auction/open fills.

## Results at 30 bps (net bps/trade)

Only the flat + continuation cell shows positive means in all three periods for H1/H3/H5/H10. H5 has the most balanced profile; H10 is highly outlier-sensitive.

| Horizon | Train mean / median (n) | 2025 mean / median (n) | 2026 partial mean / median (n) |
|---|---:|---:|---:|
| H1 | +12.9 / -14.0 (260) | +6.4 / -13.7 (110) | +9.9 / -7.7 (111) |
| H3 | +43.7 / +12.7 (181) | +41.4 / -4.5 (79) | +81.8 / +7.6 (72) |
| H5 | +65.0 / +30.3 (166) | +7.9 / +3.0 (71) | +131.8 / +48.8 (69) |
| H10 | -94.3 / +50.5 (141) | +11.1 / -30.0 (61) | +278.3 / +85.9 (62) |

Additional breadth for flat-continuation H5 (symbols with >=3 trades; positive-symbol count):
- Train: 14/19 positive.
- 2025: 7/13 positive.
- 2026 partial: 8/11 positive.

The other direction/price-path cells are inconsistent or negative. In particular, reversal in flat regimes is strongly negative. H5 falling continuation is negative in train and 2026, while rising continuation is weak and unstable.

## Cost stress — flat continuation

| Horizon | Train 10/20/30 bps | 2025 10/20/30 bps | 2026 partial 10/20/30 bps |
|---|---:|---:|---:|
| H1 | +32.9 / +22.9 / +12.9 | +26.4 / +16.4 / +6.4 | +29.9 / +19.9 / +9.9 |
| H3 | +63.7 / +53.7 / +43.7 | +61.4 / +51.4 / +41.4 | +101.8 / +91.8 / +81.8 |
| H5 | +85.0 / +75.0 / +65.0 | +27.9 / +17.9 / +7.9 | +151.8 / +141.8 / +131.8 |
| H10 | -74.3 / -84.3 / -94.3 | +31.1 / +21.1 / +11.1 | +298.3 / +288.3 / +278.3 |

## Decision

**Do not approve E08 as a tradable strategy.** Freeze flat + continuation H5 as a research candidate only. It has positive means and medians across train, 2025 and partial 2026 at 30 bps, and moderate symbol breadth, but the 2025 sample is only 71 trades and its mean is small (+7.9 bps). The large partial-2026 H5/H10 means may be regime-dependent; H10 is visibly outlier-sensitive.

Next valid step: pre-registered matched-control audit for flat-continuation H5, matching on prior 20-session volatility, cumulative return, and market conditions; non-overlapping treatment/control windows; purge split-crossing outcomes; report median paired differences and symbol breadth. Do not tune the CLV or bucket thresholds on these same periods.

No portfolio CAGR, drawdown or 15% annualized claim is supported. Trade expectancy is not a portfolio return; there is no allocation/concurrency model. This is not a blind future holdout.
