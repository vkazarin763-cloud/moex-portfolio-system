# MOEX Portfolio System

Independent portfolio construction and risk-management system for eligible MOEX shares and futures.

**Current stage:** architecture baseline only. No live trading or order execution is enabled or authorized.

## Scope
- Dynamic instrument discovery; no hard-coded ticker universe.
- LONG/SHORT only when supported by the instrument and account.
- Deterministic strategies, portfolio construction, risk controls, and rebalancing.
- Read-only data validation first, then historical simulation and paper trading.
- Optional AI research assistance only after deterministic foundations are verified.

## Strict separation
This repository is independent from `moex-tradingagents` and all MOEX EDGE repositories. No shared code, secrets, workflows, runtime, or automatic result exchange. Do not merge the projects until each is independently ready and separately reviewed.

## Safety
- No live orders in initial milestones.
- No AI-generated order approval or execution.
- Any future live mode requires separate explicit authorization and documented safeguards.

## Roadmap
See [docs/PORTFOLIO_SYSTEM_PLAN.md](docs/PORTFOLIO_SYSTEM_PLAN.md).

First implementation milestone: M0 read-only data proof. Do not start with strategies, portfolio allocation, or broker orders before data access and quality checks are proven.
