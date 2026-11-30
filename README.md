# MOEX Portfolio System

Independent portfolio construction and risk-management system for eligible MOEX shares and futures.

**Current stage:** M3 portfolio simulation implemented; CI validation pending. No live trading or order execution is enabled or authorized.

## Scope
- Dynamic instrument discovery; no hard-coded ticker universe.
- LONG/SHORT only when supported by the instrument and account.
- Deterministic strategies, portfolio construction, risk controls, and rebalancing.
- Read-only data validation, historical simulation, then paper trading.
- Optional AI research assistance only after deterministic foundations are verified.

## Strict separation
This repository is independent from `moex-tradingagents` and all MOEX EDGE repositories. No shared code, secrets, workflows, runtime, or automatic result exchange. Do not merge the projects until each is independently ready and separately reviewed.

## Safety
- No live orders; no broker credentials are used by M0-M2.
- Short stock results are hypothetical until borrow and account permissions are verified.
- No AI-generated order approval or execution.
- Any future live mode requires separate explicit authorization and documented safeguards.

## Progress
- **M0 passed:** public MOEX ISS HTTPS/TLS and daily candles for a share and a futures contract verified.
- **M1 passed:** dynamic catalogues discovered; a bounded sample was candle-probed and quality reports exported. The scan currently probes up to 30 candidates per asset type; remaining instruments are deferred, not declared eligible.
- **M2 passed:** deterministic strategy backtests, raw-price quality quarantine, event-candle review, and three-window walk-forward robustness reports.
- **M3 implemented, CI validation pending:** long-only Donchian20 portfolio simulation with up to 10 holdings, 10% per-name cap, daily cost-aware rebalancing, common-date price alignment, drawdown/volatility/turnover metrics, pairwise correlations, and equal-weight buy-and-hold benchmark.

## M2 limitations
- Initial backtest uses M1-eligible shares only. Futures require explicit expiry and roll handling before valid portfolio testing.
- SHORT returns are hypothetical and do not establish that a share is available to borrow or short.
- Raw daily candles may not be adjusted for dividends or corporate actions; results are research hypotheses, not production evidence.
- The initial run is an out-of-sample baseline, not a full walk-forward validation.

## Roadmap
See [docs/PORTFOLIO_SYSTEM_PLAN.md](docs/PORTFOLIO_SYSTEM_PLAN.md).
