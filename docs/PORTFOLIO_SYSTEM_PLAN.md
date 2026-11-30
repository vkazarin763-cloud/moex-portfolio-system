# MOEX Portfolio System — architecture decision and roadmap

**Status:** design baseline, no trading execution enabled.
**Goal:** dynamic multi-asset portfolio of MOEX shares and futures with LONG/SHORT exposure and rule-based rebalancing.

## Project boundary

This repository is an independent portfolio system. It must not depend on, import from, share secrets or workflows with, or automatically exchange results with MOEX TradingAgents or MOEX EDGE. Keep separate repositories, settings, credentials, CI workflows, and release lifecycles until both projects are independently ready and explicitly reviewed.

MOEX TradingAgents is a research lab. This repository is the portfolio construction and risk-management system. No live orders are authorized by this design.

## Decision summary

1. Do not hard-code the previous 44-stock universe. Discover instruments from the broker/exchange catalogue and filter them by instrument type, market, tradability, data quality, liquidity, and strategy eligibility.
2. Start without LLM/AI agents. Signals, portfolio construction, risk, and rebalance decisions must be deterministic, testable code.
3. Use the official Finam Trade API Python SDK (`finam-sdk`, import `finam_trade_api`) as the first broker/data integration candidate; verify compatibility before relying on it.
4. Build a small portfolio orchestration layer around the SDK rather than adopting a large framework immediately. Evaluate NautilusTrader separately through a short compatibility proof-of-concept; do not assume a Finam adapter exists.
5. No live orders in the initial milestones. First establish read-only data, reproducible tests, backtesting, and paper trading.
6. Keep brokerage execution behind an interface so a later adapter can be added without changing strategies or portfolio logic.

## Initial architecture

```
Instrument Discovery
  -> Eligibility / Liquidity / Data-Quality Filters
  -> Market Data & Feature Calculation
  -> Strategy Registry (deterministic strategies)
  -> Signal Scoring / Candidate Ranking
  -> Portfolio Manager (target exposures)
  -> Risk Gate (reject / reduce / approve)
  -> Rebalance Planner (trade deltas + turnover guard)
  -> Paper Execution / Ledger
  -> Reporting (Telegram only after reports are reliable)
```

## Instrument universe

Discover from Finam's asset catalogue (and validate exchange metadata where needed), not from a fixed ticker file.

Include eligible:
- MOEX shares, subject to liquidity, data integrity, and short availability constraints.
- MOEX futures, subject to liquidity, contract specifications, expiry/roll handling, and risk constraints.

Exclude or quarantine:
- instruments with missing, stale, or invalid data;
- inactive, archived, expired, or non-tradable instruments;
- instruments below configurable liquidity thresholds;
- contracts whose expiry/roll rules are not implemented;
- instruments for which the account cannot trade the required direction.

Short exposure is instrument-specific. Do not assume every stock is borrowable or available to short. Futures can naturally express either direction, but contract, margin, expiry, and roll risks remain.

## Core modules

- `data/`: Finam SDK adapter, catalogue discovery, OHLCV collection, data normalization, quality checks, caching.
- `universe/`: instrument metadata and eligibility rules.
- `features/`: deterministic indicators, volatility, momentum, liquidity, market regime.
- `strategies/`: independently testable strategy modules and registry.
- `signals/`: signal normalization, scoring, conflict resolution.
- `portfolio/`: target exposures, position sizing by risk, gross/net exposure, sector/underlying concentration, correlation controls.
- `risk/`: independent pre-trade and portfolio-level limits; hard vetoes.
- `rebalance/`: compare current vs target, calculate trade deltas, turnover threshold, minimum trade size, cost-aware decision.
- `execution/`: abstract interface; paper implementation first and live adapter only as a separately authorized future milestone.
- `ledger/`: positions, orders, fills, cash/margin, fees, state persistence and reconciliation.
- `reports/`: run summary, portfolio snapshot, decisions, data-health report.

## Portfolio rules

These are configurable parameters, not fixed recommendations:
- LONG and SHORT are allowed only where the instrument and account support them.
- No forced market-neutrality: net exposure can vary with opportunities and risk.
- No forced position count: portfolio size is determined by eligible candidates and risk limits.
- Rank candidates, but size positions using risk/volatility and concentration constraints—not raw score alone.
- Rebalance only when target-vs-current deviation exceeds a threshold and estimated benefit exceeds costs.
- Use entry/hold thresholds (hysteresis) to reduce churn.
- Handle futures expiry and roll as an explicit scheduled risk event.
- Risk manager can veto any proposed trade.
- Never let an LLM directly submit or approve broker orders.

## First milestones

### M0 — Data proof (read-only)
- Verify Python runtime and SDK installation in CI.
- Run a credential-free public-data smoke test.
- With Finam API credentials supplied through repository secrets/environment (never print them), perform read-only authentication, catalogue discovery, and historical-bar requests.
- Test one share and one futures contract; verify metadata, candle timestamps, OHLCV integrity, and permission errors.
- Save sanitized evidence; never log tokens or account identifiers.

### M1 — Dynamic universe
- Enumerate instruments, classify shares/futures, and filter by tradability, data quality, and liquidity.
- Produce a report of eligible, excluded, and quarantined instruments with reasons.
- No strategy signals or orders.

### M2 — Baseline strategy and portfolio simulation
- Add a small deterministic strategy set (trend/momentum, breakout, mean reversion as separate hypotheses).
- Test on chronological data with fees, slippage, no look-ahead, out-of-sample and walk-forward splits.
- Implement multi-instrument ledger and portfolio target weights/exposures.

### M3 — Portfolio Manager and rebalance
- Target exposures, long/short ranking, risk-based sizing, correlation/concentration controls.
- Cost-aware rebalance plan; record every decision and its reason.
- Unit tests for reversals, partial reductions, missing data, stale signals, contract rolls, and risk vetoes.

### M4 — Paper mode
- Scheduled read-only market scans and simulated fills.
- Persist portfolio state across runs; reconcile simulated orders/positions.
- Telegram summary only after core reports are reliable.

### M5 — Research assistant (optional)
- AI may read verified data and reports, propose hypotheses, diagnose regime/strategy changes, and create candidate experiments.
- AI output must be structured, logged, and tested by deterministic validators/backtests.
- AI cannot bypass risk rules or execute orders.

### M6 — Live execution (not authorized)
- Requires separate explicit authorization, account allowlist, tiny test scope, kill switch, order/position reconciliation, and independent risk checks.
- No live execution until paper mode and operational safeguards have passed a documented review.

## Acceptance criteria for M0

- CI smoke test passes without secrets.
- Read-only Finam test is opt-in and safe.
- Catalogue includes both share and futures records (if API permissions provide them); report unavailable categories clearly.
- No hard-coded 44-symbol universe.
- No order placement, order-placement imports, or enabled live execution path.
- All outputs report data timestamp/timezone, missing/duplicate/invalid candles, and instrument eligibility reason.
