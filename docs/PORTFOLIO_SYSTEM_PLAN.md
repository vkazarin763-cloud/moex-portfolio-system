# MOEX Portfolio System — architecture decision and roadmap

**Status:** M3.5 hypothetical SHORT/LONG-SHORT research implemented; CI validation pending; no trading execution enabled.
**Goal:** dynamic multi-asset MOEX portfolio with rule-based signals, portfolio construction, risk controls, and rebalancing.

## Project boundary

This repository is independent from MOEX TradingAgents and all MOEX EDGE repositories. No shared code, secrets, workflows, runtime, or automatic result exchange until each project is independently ready and explicitly reviewed. No live orders are authorized.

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

### M3.5 — SHORT and LONG/SHORT portfolio research: IMPLEMENTED, CI VALIDATION PENDING
- Compare LONG-only, SHORT-only, and LONG/SHORT on the same clean share sample and common-date calendar.
- Donchian20 breakout direction with 20-observation cross-sectional momentum ranking.
- Three chronological non-overlapping out-of-sample windows; each starts flat.
- LONG-only and SHORT-only: up to 10 names, max 10% absolute weight per name, gross exposure up to 100%.
- LONG/SHORT: up to five longs and five shorts; each side targets up to 50% gross exposure, max 10% per name.
- Apply the same 5 bps fee and 5 bps slippage to absolute signed-weight turnover.
- Test illustrative annual borrow-cost scenarios of 5%, 15%, and 30%, charged daily on short exposure.
- Report return, CAGR, max drawdown, Sharpe, turnover, gross exposure, and short exposure.
- Borrow assumptions are sensitivity scenarios, not actual broker quotes. No borrow availability, dividend compensation, margin, recall, or forced buy-in is modeled.

**M3.5 acceptance:** unit tests pass; live CI run completes and produces JSON/CSV reports. Compare the three variants across aggregate and each chronological window; do not select a winner from aggregate return alone.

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
\n\n### M3.6 — SHORT random benchmark\n\nCompare the M3.5 hypothetical SHORT strategy against 1,000 random short portfolios. Match daily holdings count and gross short exposure, and approximately match turnover using 12 random candidates per day. Report aggregate and three-window results under 5%, 15%, and 30% illustrative borrow assumptions. Do not promote SHORT unless it demonstrates robust out-of-sample advantage over the random benchmark.\n