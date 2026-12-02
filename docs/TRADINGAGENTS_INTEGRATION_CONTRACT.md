# MOEX TradingAgents ↔ Portfolio System integration contract

**Status:** design contract only; no runtime connection is enabled.
**Purpose:** let `moex-tradingagents` act as a research service for `moex-portfolio-system` without sharing execution code, credentials, or portfolio state.

## Repository responsibilities

- `moex-tradingagents` proposes falsifiable strategy hypotheses, runs research/backtests, and publishes auditable reports.
- `moex-portfolio-system` independently validates report structure and evidence, maintains its own strategy registry, detects market regime, selects among eligible strategies, and controls its paper portfolio.
- Neither repository may submit broker orders. This integration is research/paper-only.

## Data exchange

Exchange versioned JSON artifacts, not Python imports or shared secrets. The initial handoff is one-way: TradingAgents publishes a report artifact; Portfolio System downloads or receives an explicitly supplied artifact and validates it locally. No cross-repository workflow dispatch, token, or automatic artifact fetch is enabled in this phase.

Canonical schema: `schemas/strategy-research-report.schema.json`.

Each report must include:
- schema version, unique report ID, creation time, source repository/commit, and run URL;
- instrument universe, exchange, candle timeframe, data start/end, and data-quality summary;
- candidate strategy ID, family, exact rule/parameters, permitted direction, and signal timing;
- execution assumptions: next-bar timing, commission, slippage, borrow assumptions for SHORT;
- chronological train/validation/OOS boundaries, per-window metrics, and benchmark comparisons;
- auditor status, limitations, and explicit promotion decision.

## Eligibility policy

1. Missing fields, invalid schema, unknown source commit, stale data, or failed tests => reject.
2. `NOT_RUN`, `REJECTED`, or `INSUFFICIENT_EVIDENCE` => never eligible for selection.
3. `CANDIDATE` means research-worthy only; it is not a profitable or production-ready strategy.
4. Only `CONFIRMATION_PASSED` may enter the Portfolio System's paper-only strategy registry, and only after independent local revalidation on a genuinely untouched chronological period.
5. The selector may choose `NO_TRADE` at any time. It must not be forced to choose the highest historical return.
6. No report can authorize live trading or override risk controls.

## Adaptive selection design

The Portfolio System selector must use only information available at decision time:
- classify regime from completed candles (trend, volatility, breadth/liquidity where available);
- score eligible strategies using prior out-of-sample evidence relevant to that regime;
- penalize uncertainty, sample scarcity, turnover, drawdown, and cost sensitivity;
- impose a minimum evidence threshold and switching hysteresis/cooldown;
- compare against no-trade and simple benchmarks;
- record the selected strategy, alternatives, regime, evidence snapshot, and reason for every decision.

The selector itself must be evaluated walk-forward. Strategy selection and strategy returns must be measured together; it is not enough to show that individual strategies worked in hindsight.

## Current known limitations

The current TradingAgents PR is still a draft and its deterministic researcher is a bounded hypothesis generator, not a fully autonomous LLM strategy inventor. Previous ATR and EMA/ADX candidates failed their stated evidence screens; those consumed holdouts must not be reused for tuning. Pair research is statistical discovery only and has not established a profitable pair-trading rule.

## Phased implementation

- **Phase A (this PR):** publish the contract and schema; keep repositories isolated.
- **Phase B:** implemented in Portfolio System: Draft 2020-12 schema validator, fixture tests, and dedicated CI; test only with saved sample reports.
- **Phase C:** make TradingAgents publish schema-compliant artifacts with immutable run/commit metadata.
- **Phase D:** manually pass artifacts into Portfolio System and independently revalidate.
- **Phase E:** implement regime-aware selector and walk-forward meta-strategy evaluation.
- **Phase F:** optional automated artifact exchange only after permissions, provenance, replay protection, and failure handling are reviewed.

## Non-goals / safety invariants

- No copied API keys, GitHub tokens, broker credentials, or secrets.
- No shared runtime or direct Python imports between repositories.
- No automatic acceptance of agent recommendations.
- No real orders, live execution, or AI approval of orders.
