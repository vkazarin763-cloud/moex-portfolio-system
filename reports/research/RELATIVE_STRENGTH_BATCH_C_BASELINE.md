# Relative Strength Batch C — frozen research baseline

Branch: `experiment/market-pattern-discovery`  
Final successful workflow: [run #47208195646](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47208195646)  
Artifact: `relative-strength-batch-c-v1` (ID `15776481634`)  
Market snapshot: persisted daily equities only; no candle download. Last candle: 2026-12-03.

## Method

- Universe: 39 equities in the saved snapshot; one additional symbol excluded for insufficient history.
- At each rebalance date, rank all symbols with sufficient history by trailing close-to-close return over 20, 60 or 120 sessions, ending 5 sessions before the signal date.
- Long top quintile; short bottom quintile. Equal-weight each leg.
- Signal at close; enter next available session open; exit at close after H=1/3/5/10 sessions.
- Rebalance every H dates in the union of available instrument dates; require at least 10 eligible symbols at a ranking date. This avoids dropping 2025 merely because some symbols have shorter histories.
- Paired return is the equal-weighted combination of LONG-leg return and SHORT-leg P&L: (mean LONG return + mean SHORT directional P&L)/2, less one round-trip cost per leg (equivalent to 30 bps on the equally weighted pair when both legs use the same 30 bps assumption).
- Stress costs: 10/20/30 bps per leg. Results below show 30 bps unless stated.
- Train through 2024; validation 2025; partial test 2026.

## Equal-weighted LONG+SHORT pair, net bps at 30 bps per leg

| Lookback | Hold H | 2025 mean | 2026 partial mean | 2025 positive cohorts | 2026 positive cohorts |
|---:|---:|---:|---:|---:|---:|
| 20 | 1 | -28.9 | -31.2 | 29.2% | 34.1% |
| 20 | 3 | -40.3 | -28.3 | 40.5% | 42.9% |
| 20 | 5 | -35.4 | -40.6 | 40.0% | 41.3% |
| 20 | 10 | -47.8 | -23.9 | 45.8% | 43.5% |
| 60 | 1 | -28.4 | -31.4 | 29.2% | 31.5% |
| 60 | 3 | -36.0 | -48.8 | 41.7% | 39.5% |
| 60 | 5 | -47.3 | -60.1 | 42.0% | 41.3% |
| 60 | 10 | -94.1 | -78.1 | 45.8% | 47.8% |
| 120 | 1 | -23.5 | -28.0 | 33.2% | 33.2% |
| 120 | 3 | -9.0 | -34.6 | 51.2% | 44.7% |
| 120 | 5 | -2.7 | -32.1 | 50.0% | 47.8% |
| 120 | 10 | +34.5 | -59.4 | 62.5% | 39.1% |

## Interpretation

- No robust relative-strength strategy found. Every 2026 partial-test pair mean is negative after 30 bps per leg.
- The only positive 2025 pair mean is 120-session lookback / 10-session holding (+34.5 bps), but it reverses sharply in 2026 (-59.4 bps). Only 24 and 23 cohorts were observed respectively; not sufficient to accept it.
- At lower assumed costs, 120/5 gives +17.3 bps in 2025 at 10 bps per leg, but -12.1 bps in 2026. 120/10 gives +54.5 bps in 2025 at 10 bps per leg, but -39.4 bps in 2026.
- Individual legs are also weak: the LONG leg's mean is negative in almost every period/horizon combination; SHORT-leg mean is usually negative too. Some isolated positive short results do not rescue the combined pair.
- Symbol breadth is mixed and varies by year; for example, at 60/5 and 30 bps, profitable-symbol breadth is 7/20 LONG and 11/27 SHORT in 2025, versus 3/25 LONG and 11/21 SHORT in 2026.

## Corrections and safeguards

- Initial implementation required a date common to every symbol, which left no useful 2025 observations because newer listings have shorter histories. Fixed to use the union of dates and rank only symbols with data and sufficient history, requiring at least 10 eligible symbols.
- Initial pair-return formula subtracted SHORT P&L instead of adding it. Fixed and covered with a unit test verifying that +1% LONG and +1% SHORT P&L produce +70 bps net when each leg costs 30 bps.
- Final workflow passed unit tests, restored the persisted snapshot, completed the audit and uploaded the report.

## Data quality and limitations

- 39 usable equities; one excluded for short history; snapshot ends 2026-12-03.
- 1,122 calendar dates remain unmapped in the stored calendar; weekday fallback is used for some rows. Union-date sampling reduces missing-history bias but does not guarantee perfect exchange-session alignment.
- This is a relative-return research simulation, not a fully executable account equity curve. No CAGR or portfolio drawdown is claimed.
- Flat transaction costs are assumptions, not measured ticker-specific execution costs. Borrow availability/fees, financing, spreads, slippage, dividends, corporate actions, taxes and market impact are not fully modelled.
- Universe survivorship and changing constituents may bias results; no futures included.
- 2026 is partial and not a blind independent test. Multiple lookbacks/horizons create multiple-testing risk.
- Research only: no broker access, live orders, allocation or position sizing.

Frozen baseline for comparison only. No strategy approved.
