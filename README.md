# MOEX Portfolio System

Independent portfolio construction and risk-management system for eligible MOEX shares and futures.

**Current stage:** M3.5 hypothetical SHORT/LONG-SHORT research added to the read-only pipeline. No live trading or order execution is enabled or authorized.

## Scope
- Dynamic instrument discovery; no hard-coded ticker universe.
- LONG/SHORT research only; actual shorting requires verified instrument borrow and account permissions.
- Deterministic strategies, portfolio construction, risk controls, and rebalancing.
- Read-only data validation and historical simulation before any future paper mode.
- Optional AI research assistance only after deterministic foundations are verified.

## Strict separation
This repository is independent from `moex-tradingagents` and all MOEX EDGE repositories. No shared code, secrets, workflows, runtime, or automatic result exchange. Do not merge the projects until each is independently ready and separately reviewed.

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
- **M3.5 added:** hypothetical SHORT-only and LONG/SHORT portfolio comparisons, three chronological out-of-sample windows, and 5%/15%/30% annual borrow-cost sensitivity. Awaiting CI validation.

## Research limitations
- The tested share sample is bounded and does not represent the complete MOEX catalogue.
- Raw daily candles may not be adjusted for dividends or corporate actions.
- Short simulations do not verify borrow availability, recalls, margin, forced buy-ins, or actual broker financing rates.
- Futures remain excluded until expiry and roll handling is specified.
- Results are research hypotheses, not production evidence.

## Roadmap
See [docs/PORTFOLIO_SYSTEM_PLAN.md](docs/PORTFOLIO_SYSTEM_PLAN.md).
\n\n## M3.6 — SHORT Monte Carlo benchmark\n\nM3.6 compares the hypothetical Donchian20 SHORT portfolio with 1,000 random short portfolios. Random portfolios are matched daily to the strategy's number of short holdings and gross short exposure; turnover is approximately matched by selecting the closest-turnover candidate from 12 random portfolios. Three chronological OOS windows and 5%, 15%, and 30% illustrative borrow-rate scenarios are reported. Research only; no broker or order execution.\n