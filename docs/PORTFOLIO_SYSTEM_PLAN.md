# MOEX Portfolio System — architecture decision and roadmap

**Status:** M2 deterministic research baseline; no trading execution enabled.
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
- Candle quality/freshness checks for up to 30 candidates per asset type.
- JSON/CSV artifact with eligible and deferred instruments.
- Deferred instruments are not treated as eligible.

### M2 — Deterministic strategy research: IMPLEMENTED, FIRST CI RUN PENDING
- Three independent hypotheses: SMA trend (20/50), Donchian breakout (20), mean reversion (20-period z-score).
- Historical daily candles downloaded from public MOEX ISS for up to eight M1-eligible shares selected by recent average share volume.
- Chronological 70/30 split; metrics calculated on the later test segment.
- Signal is formed at the current close; simulated return begins after that close to avoid look-ahead.
- Fee and slippage assumptions are applied when exposure changes.
- JSON/CSV reports include data dates, test split, return, CAGR, max drawdown, Sharpe, and position changes.
- Short side is explicitly hypothetical. No account borrow availability is inferred.
- Raw ISS corporate-action/dividend adjustment is not verified; results remain exploratory.

**M2 acceptance:** unit tests pass; live CI run downloads sufficient histories, produces reports, and completes all strategy runs without data errors. Do not rank or select a production strategy based on one run.

### M3 — Portfolio Manager and rebalance
- Target exposures and ranking across eligible instruments.
- Risk-based sizing, gross/net exposure, volatility and concentration controls.
- Cost-aware rebalance plan with reasons and risk vetoes.
- Separate futures contract expiry/roll specification before adding futures to portfolio backtests.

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
- No short stock assumption without verified borrow/account permission.
- No futures portfolio backtest without expiry/roll handling.
