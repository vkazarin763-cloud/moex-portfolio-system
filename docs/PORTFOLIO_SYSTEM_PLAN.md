# MOEX Portfolio System — architecture decision and roadmap

**Status:** M3.9 Donchian robustness research completed; M5.1 report contract, validator, fixture tests, and dedicated CI are implemented in a draft PR. Research only; no trading execution enabled.
**Goal:** dynamic multi-asset MOEX portfolio with rule-based signals, portfolio construction, risk controls, and rebalancing.

## Project boundary

This repository remains runtime- and credential-isolated from MOEX TradingAgents and all MOEX EDGE repositories. A versioned JSON research-report contract is defined for a future manually reviewed handoff; no automatic exchange, shared code, or runtime is enabled. No live orders are authorized.

## Key decisions

1. Discover instruments dynamically; do not hard-code the previous 44-stock universe.
2. Build deterministic and testable strategy/portfolio foundations before considering AI agents.
3. Keep shares and futures separate until futures expiry, contract specifications, and roll handling are implemented.
4. Broker integration is read-only first; no live orders or copied credentials.
5. Short stock performance in research is hypothetical until borrow availability and account permissions are confirmed.
6. Keep future execution behind an interface; paper execution precedes any separately authorized live adapter.

## Architecture

```
Dynamic Discovery -> Data Quality / Liquidity -> Features
 -> Strategy Registry -> Signal Ranking -> Portfolio Manager
 -> Independent Risk Gate -> Rebalance Planner
 -> Paper Ledger -> Reports / Monitoring
```

## Current milestones

### M0 — Public data proof: PASSED
- Credential-free public MOEX ISS access and TLS verification.
- Daily share and futures candle retrieval.
- Basic OHLCV validation.

### M1 — Dynamic universe: PASSED WITH BOUNDED COVERAGE
- Dynamic discovery of share and futures catalogues.
- Candle quality/freshness checks for a bounded candidate sample.
- JSON/CSV artifact with eligible and deferred instruments.
- Deferred instruments are not treated as eligible.

### M2 — Deterministic strategy research: IMPLEMENTED
- SMA trend (20/50), Donchian breakout (20), and mean-reversion (20-period z-score).
- Historical daily candles from public MOEX ISS; chronological test split.
- Signal is formed at the current close; simulated return begins after that close.
- Fee and slippage assumptions applied when exposure changes.
- Short side in M2 is hypothetical and does not imply borrow availability.
- Raw corporate-action/dividend adjustment is not verified.

### M3-M3.4 — LONG portfolio research: IMPLEMENTED
- Long-only Donchian20 cross-sectional portfolio over the quality-approved M2 share sample.
- Up to 10 holdings, 10% per-name cap, daily cost-aware rebalancing.
- Filter, walk-forward, adaptive exposure, and random-portfolio diagnostics.
- These tests do not establish a robust or production-ready edge.

### M3.5-M3.6 — SHORT research: IMPLEMENTED, RESEARCH-ONLY
- Hypothetical SHORT and LONG/SHORT comparisons with 5%, 15%, and 30% illustrative borrow-cost scenarios.
- 1,000 random SHORT portfolio paths with matching daily holdings count and gross exposure and closest-feasible turnover matching.
- Borrow availability, recalls, margin, forced buy-in, dividend compensation and actual broker financing are not verified.
- M3.6 did not establish a robust advantage over random portfolios; SHORT is not promoted.

### M3.7 — Strategy discovery grid: IMPLEMENTED, CI PASSED
- Compare nine deterministic LONG candidates: Donchian20/55, momentum20/60/120, SMA20/50, SMA50/100, volatility-adjusted momentum60, and 20-day mean reversion.
- Same quality-approved share sample, common-date calendar, daily close-to-close timing and transaction-cost assumptions.
- Three chronological non-overlapping OOS windows; each starts flat.
- Discovery is exploratory; multiple testing creates selection bias. No strategy is promoted automatically.

### M3.8 — Fair random controls: IMPLEMENTED, CI VALIDATION PENDING
- For every M3.7 candidate and each of three chronological windows, generate 1,000 random long-only control paths.
- Match daily holdings count and gross exposure exactly; choose random names uniformly from the same clean universe.
- Match turnover to the closest feasible integer overlap using random retention; report residual matching error.
- Apply identical close-to-close returns and transaction costs; reset paths at each window.
- Report strategy return/Sharpe against random distributions and empirical exceedance percentages.
- This is a diagnostic, not proof of future profitability; residual turnover mismatch and equal-weight controls remain limitations.

### M3.9 — Donchian robustness grid: IMPLEMENTED
- Test Donchian lookbacks 15, 20, 25, 30, 40, 55, and 70 across the same three chronological windows.
- Re-run each period at 5, 10, 20, 30, and 40 bps per 100% portfolio turnover; 10 bps matches the M3.7 fee-plus-slippage assumption.
- Report each window separately and summarize positive-window count, mean window return/Sharpe, and worst drawdown.
- No parameter is automatically selected or promoted. This reuses the existing historical sample and is not independent future-data validation.

### M5.1 — TradingAgents research handoff: IMPLEMENTED IN DRAFT PR
- Versioned JSON Schema for provenance, data quality, exact strategy rules, execution assumptions, OOS windows, audit status, and evidence decision.
- Independent validator using JSON Schema Draft 2020-12 and strict format checks.
- Fixture tests cover missing provenance, invalid dates, duplicate symbols, failed audits, and candidate-vs-confirmed eligibility.
- Dedicated GitHub Actions workflow runs the contract tests.
- Even a CONFIRMATION_PASSED report remains blocked pending independent Portfolio System revalidation.
- No cross-repository workflow dispatch, shared secrets, broker connection, or live orders.

### M4 — Paper mode
- Scheduled read-only scans and simulated fills.
- Persistent portfolio state, ledger, reconciliation, and reliable reports.
- Telegram summaries only after paper reports are stable.

### M5 — Optional AI research assistant
- AI can propose hypotheses and experiments against verified data.
- Every proposal must pass deterministic tests and backtests.
- AI cannot approve or execute orders.

### M6 — Live execution: NOT AUTHORIZED
Requires separate explicit authorization, account allowlist, kill switch, reconciliation, and independent risk review.

## Safety invariants
- No live trading in M0-M5.
- No secrets copied from other repositories.
- No AI order approval or execution.
- No assumption that any share is borrowable.
- No futures portfolio backtest without expiry/roll handling.
