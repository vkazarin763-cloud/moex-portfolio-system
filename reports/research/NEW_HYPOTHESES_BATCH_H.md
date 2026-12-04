# New Hypotheses Batch H — stock versus market interaction

Date: 2026-12-04  
Branch: `experiment/market-pattern-discovery`  
Status: preregistered first screen; not tested or approved.  
Data: persisted daily OHLCV snapshot; no candle download; equities only.

## Research question
Does a stock's relationship to the broad cross-section add information beyond its own price history? Use a robust internal market proxy (cross-sectional median of same-day constituent returns; at least 10 names). This is not the official MOEX index.

## Common method
- Build daily stock returns and the same-day median market proxy on the union of dates; include a date only with >=10 available equities.
- Breadth = fraction of available equities with positive daily return. Dispersion = cross-sectional standard deviation of daily returns.
- Market 20-session return/volatility use only the 20 proxy observations strictly before the signal date.
- Signal at close; entry next available instrument open; exit at close after H1/H3/H5/H10 instrument sessions.
- Per-symbol, per-hypothesis/horizon non-overlapping trades. Purge exits crossing chronological split.
- All thresholds fitted on train (through 2024-12-31) only. Train, 2025, partial 2026 reported separately.
- Costs 10/20/30 bps round-trip. No portfolio CAGR without allocation model.

## H01 — Breadth-confirmed market thrust
Feature: same-day market proxy return and breadth. Train q67 of absolute market return; train q80 of breadth and q20 of breadth.
Signal: market proxy return >= +q67(abs return) AND breadth >= q80 => LONG eligible stocks; market proxy return <= -q67 AND breadth <= q20 => SHORT eligible stocks.
Question: does broad participation confirm directional market moves?

## H02 — Stock/market divergence convergence
Feature: stock daily return residual = stock return - beta * market proxy return. Beta estimated from the preceding 60 aligned observations only (minimum 40); no current-day data in beta. Train q10/q90 residual thresholds.
Signal: market proxy positive and residual <= q10 => LONG stock; market proxy negative and residual >= q90 => SHORT stock.
Question: do extreme relative laggards/overreactors converge toward the market direction?

## H03 — Breadth/price disagreement
Feature: trailing 20-session market proxy return strictly before signal date, plus same-day breadth. Train q20/q80 breadth thresholds.
Signal: prior market trend positive with current breadth <= q20 => SHORT; prior market trend negative with current breadth >= q80 => LONG.
Question: does weak participation during an established uptrend, or unusually broad participation during a downtrend, predict reversal?
This avoids the logical impossibility of combining a positive median daily return with an extremely low advancing share (or vice versa).

## H04 — Dispersion shock with market direction
Feature: same-day cross-sectional return dispersion. Train q80 threshold. Signal only when dispersion exceeds q80; direction follows same-day market proxy (LONG if positive, SHORT if negative).
Question: does a high-dispersion market move persist, or is it merely noisy? This is a directional event study, not a claim that dispersion itself is tradable.

## H05 — High-beta participation in established market trend
Feature: trailing 60 aligned observations beta (minimum 40), calculated strictly before signal date; trailing 20-session market proxy return also strictly before signal date. Train q80 beta and q67 absolute market trend thresholds.
Signal: if prior 20-session market trend is positive and beta >= q80 => LONG; if trend negative and beta >= q80 => SHORT.
Question: do high-beta stocks participate more reliably in an established market trend?

## Falsification and promotion
- Report counts, mean/median net bps, win rate, profit factor, symbol breadth (>=3 trades), top-five positive-trade concentration, and cost stress.
- Include all five hypotheses and all horizons; do not cherry-pick a single positive cell.
- No matched-control claim in this first screen. Any possible candidate needs a separately frozen matched-control audit.
- 2025 and partial 2026 have been inspected in prior research; not blind holdouts.
- Data quality: universe, last candle, invalid/duplicate/missing rows, unmapped calendar dates.
- Research only. No live orders, broker integration, position sizing, allocation, or futures.
- No candidate promoted from one positive period/horizon. No claim of 15% annualized portfolio return from trade-level results.

## Planned execution
One deterministic script, tests, and GitHub Actions workflow restoring persisted data only. All hypotheses remain untested until a successful run and report inspection.


## Audit status — completed, no promotion

- Corrected audit report: [BATCH_H_AUDIT_BASELINE.md](BATCH_H_AUDIT_BASELINE.md).
- Corrected successful workflow [#47280401927](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47280401927); tests/compile, persisted snapshot restore and audit passed; no new candle download.
- 39 usable equities; last candle 2026-12-03; 1,247 eligible market-proxy dates; 1,122 unmapped calendar dates; zero invalid OHLC rows and zero duplicates.
- H03 was corrected before the final run: prior 20-session market trend is compared with current-day breadth. The original same-day median-return/breadth condition was logically impossible at the selected extreme thresholds.
- At H5 / 30 bps, H01: +15.6 bps train, +65.1 in 2025, -32.7 in partial 2026; H02: +6.5, -11.0, -33.3; H03: -60.4, -158.5, -15.0; H04: +22.4, -144.0, -87.7; H05: +22.5, +18.4, -6.8.
- No stable candidate across periods/horizons. No promotion and no evidence of stable 15% annualized portfolio return.
