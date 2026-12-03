# Batch E01–E02 — Overnight Gaps and Intraday Decomposition

Status: exploratory research completed; E01 later failed delayed-entry robustness audit and is rejected as a tradable strategy. See [E01 H1 robustness audit](E01_H1_ROBUSTNESS_AUDIT_BASELINE.md).
Workflow: [run #47210129152](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47210129152)
Commit: `beed0c652fead98882292d49e51c18042c901d30`
Artifact: `overnight-gap-intraday-batch-e01-e02-v1` (ID `15776963465`, expires 2027-01-02).
Branch: `experiment/market-pattern-discovery`.

## Data and method

- 39 usable equities; one excluded for insufficient history.
- Reused the persisted daily OHLCV snapshot; no candle download.
- Snapshot last candle: 2026-12-03.
- Calendar coverage incomplete: 1,122 unmapped dates; weekday fallback/union of available instrument dates remains a limitation.
- E01 gap threshold: absolute overnight gap at or above the training-only 80th percentile, **0.81037%**. Threshold fitted only on observations dated through 2024-12-31 (22,849 gap observations).
- E01 direction cells: fade/continue, separately for gaps aligned/opposed to prior five-session trend. Entry assumed at session open; exit at close after H sessions.
- E02: daily cross-sectional top/bottom quintiles with at least 10 eligible symbols. Equal-weight LONG top quintile and SHORT bottom quintile. Overnight ranks measured at open; intraday ranks measured at close and entered next open. Cohorts spaced H sessions apart to avoid overlap.
- Costs: 10/20/30 bps per trade/leg, round-trip stress assumptions.

## E01 — Aggregate large-gap fade

At 30 bps round-trip cost per trade:

| Holding H | Train mean / median (bps) | 2025 validation mean / median | 2026 partial mean / median | Trades: train / 2025 / 2026 |
|---:|---:|---:|---:|---:|
| 1 | +25.0 / +55.1 | +29.3 / +48.9 | +42.4 / +48.0 | 4,534 / 1,187 / 852 |
| 3 | +17.1 / +55.8 | +11.3 / +23.4 | +32.3 / +59.8 | 3,319 / 880 / 646 |
| 5 | -2.5 / +39.7 | +14.8 / +43.0 | +23.3 / +49.6 | 2,707 / 737 / 550 |
| 10 | -0.6 / +51.3 | -38.4 / +43.0 | +2.8 / +32.5 | 1,904 / 540 / 411 |

H1 is the clearest result: positive mean and median in train, 2025 validation and 2026 partial test. At H1 the mean after costs was:
- Train: +45.0 / +35.0 / +25.0 bps at 10 / 20 / 30 bps costs.
- 2025: +49.3 / +39.3 / +29.3 bps.
- 2026 partial: +62.4 / +52.4 / +42.4 bps.

H1 breadth among symbols with at least 10 trades at 30 bps:
- Train: 18 positive of 34.
- 2025: 20 positive of 29.
- 2026 partial: 15 positive of 21.

Top-five winning trades contributed only 2.0%, 4.2%, and 7.2% of positive gross P&L in train, validation and partial test respectively. This does not look dominated by only a few huge winners at the pooled-trade level. However, positive-symbol breadth is not uniformly strong, especially in train.

Both trend-aligned and counter-trend large gaps had positive H1 fade means in all three periods; continuation was negative in all three. The aggregate fade result is therefore not dependent on whether the gap agrees with the prior five-session trend.

**Interpretation:** large overnight gaps show a promising short-horizon fade effect in this dataset. It is not yet a tradable/approved strategy. The key threat is execution: the assumed entry is the opening price after observing the gap. Daily OHLC cannot verify whether that price was executable after the open became known, or quantify auction spread/slippage. The 30 bps cost is a stress assumption, not measured execution.

## E02 — Cross-sectional overnight/intraday ranking

At 30 bps per leg, equal-weighted LONG top quintile + SHORT bottom quintile pair mean:

| Horizon | Overnight gap → intraday response: train / 2025 / 2026 | Intraday return → forward intraday: train / 2025 / 2026 |
|---:|---:|---:|
| 1 | -42.6 / -48.7 / -51.8 | -53.8 / -50.8 / -56.8 |
| 3 | -33.2 / -53.1 / -52.2 | -44.9 / -57.4 / -59.8 |
| 5 | -23.5 / -56.7 / -75.2 | -40.4 / -50.4 / -73.3 |
| 10 | +15.2 / -51.2 / -138.3 | -5.3 / -42.6 / -69.5 |

All 2025 and 2026 partial results are negative across both E02 variants and all horizons. E02 is rejected in its tested form; do not optimize it against these test results.

## Decision

- **Keep E01 H1 large-gap fade as a research candidate only.**
- Do not approve it for live trading or claim a 15% annualized portfolio return.
- Reject E02 as currently defined.
- E01 H3 is weaker but positive across periods; H5/H10 are not robust enough.
- Next mandatory work before considering E01 further:
  1. delayed-entry sensitivity (e.g. close-of-signal-day / next-open alternatives where timing permits) to quantify dependence on opening-price execution;
  2. per-symbol training-only gap thresholds versus the current pooled threshold;
  3. year-by-year and symbol-by-symbol stability, including leave-one-symbol-out;
  4. cost stress beyond 30 bps and explicit spread/auction slippage assumptions if evidence is available;
  5. freeze the candidate and test on genuinely new data when available.

## Limitations

2026 is partial through 2026-12-03 and is not a blind independent test after the wider exploratory programme. Multiple hypotheses/horizons create multiple-testing risk. The equity universe may have survivorship bias. Calendar mapping is incomplete. Daily bars cannot model opening-auction execution. Dividends, corporate actions, spread, slippage, financing, borrow, taxes and market impact are not fully modelled. Trade expectancy is not portfolio CAGR/drawdown; no allocation or concurrency model was used. Equities only; futures excluded. Research only; no broker access, live orders, capital allocation or position sizing.
