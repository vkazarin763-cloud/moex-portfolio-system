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

## Current progress — M1\n- M0 public ISS proof passed: TLS verified, 4 validation tests passed, live share and futures candles retrieved.\n- M1 dynamic universe scan added: catalogues are enumerated dynamically, a bounded sample is tested for fresh valid daily candles, and eligible/excluded/deferred reasons are exported as JSON/CSV artifacts.\n- M1 currently scans at most 30 candidates per asset type per CI run; unprobed catalogue entries are explicitly marked deferred, not falsely classified.\n\n## Current progress — M0
- Added a credential-free, read-only MOEX ISS smoke test for the shares (`stock/shares/TQBR`) and futures (`futures/forts/RFUD`) catalogues.
- The script discovers instruments dynamically, requests daily candles, and checks OHLCV integrity.
- Added local validation tests and a GitHub Actions workflow (manual run plus scheduled weekday check).
- This public ISS probe is only the first data-path proof. Finam authenticated read-only access remains a separate pending check and will require a dedicated secret in this repository; no credentials are copied from other projects.

Do not start strategies, portfolio allocation, or broker orders before M0 data access and quality checks are proven.
