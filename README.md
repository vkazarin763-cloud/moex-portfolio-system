# MOEX Portfolio System

Independent portfolio construction and risk-management system for eligible MOEX shares and futures.

**Current stage:** M3.9 Donchian parameter/cost robustness added to the read-only research pipeline. No live trading or order execution is enabled or authorized.

## Scope
- Dynamic instrument discovery; no hard-coded ticker universe.
- LONG/SHORT research only; actual shorting requires verified instrument borrow and account permissions.
- Deterministic strategies, portfolio construction, risk controls, and rebalancing.
- Read-only data validation and historical simulation before any future paper mode.
- Optional AI research assistance only after deterministic foundations are verified.

## Strict separation
This repository remains runtime- and credential-isolated from `moex-tradingagents` and all MOEX EDGE repositories. A versioned JSON research-report contract is being defined for a future manually reviewed handoff; no automatic result exchange, shared code, secrets, or runtime is enabled.

## Safety
- No live orders; no broker credentials are used by the research pipeline.
- Short stock results are hypothetical until borrow availability and account permissions are verified.
- No AI-generated order approval or execution.
- Any future live mode requires separate explicit authorization and documented safeguards.

## Progress
- **M0 passed:** public MOEX ISS HTTPS/TLS and daily candles verified.
- **M1 passed with bounded coverage:** dynamic catalogues discovered and a sample candle-probed; deferred instruments are not declared eligible.
- **M2 passed:** deterministic strategy backtests, raw-price quality quarantine, event-candle review, and walk-forward reports.
- **M3-M3.4 implemented:** long-only portfolio, filters, walk-forward tests, adaptive exposure, and random-portfolio benchmark.
- **M3.5-M3.6 implemented:** hypothetical short/long-short research and a 1,000-path random SHORT benchmark. No robust SHORT edge established.
- **M3.7 passed:** nine-candidate LONG strategy discovery grid with three chronological OOS windows.
- **M3.8 passed:** 1,000 random controls per candidate and OOS window, matched to holdings count and gross exposure with closest-feasible turnover matching.
- **M3.9 added:** Donchian lookback grid (15–70 days) and five transaction-cost scenarios (5–40 bps), reported separately across three chronological windows. CI validation pending.

## Research limitations
- The tested share sample is bounded and does not represent the complete MOEX catalogue.
- Raw daily candles may not be adjusted for dividends or corporate actions.
- Short simulations do not verify borrow availability, recalls, margin, forced buy-ins, or actual broker financing rates.
- M3.8 turnover matching is approximate where exact integer overlap is infeasible.
- Futures remain excluded until expiry and roll handling is specified.
- Multiple candidate testing creates selection bias; future independent validation is required.
- Results are research hypotheses, not production evidence.

## Roadmap
See [docs/PORTFOLIO_SYSTEM_PLAN.md](docs/PORTFOLIO_SYSTEM_PLAN.md).
