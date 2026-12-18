# Autonomous Fundamental Portfolio Engine

## Purpose

Add a separate, long-horizon MOEX equity portfolio engine inside this repository. It is independent of the existing external-signal collector, intraday scanner, Telegram signal delivery and virtual-trade ledgers.

The engine autonomously researches companies, constructs and manages a long/short equity portfolio, and submits real orders through Finam. It does not ask the user to approve each trade. Telegram is reporting and alerting only, never an execution gate.

## Phase-one scope

- MOEX shares only. Futures and options are excluded.
- Long and short positions are allowed only when the Finam account and the specific instrument support the operation.
- Initial position sizing uses the minimum available tradable lot.
- Portfolio size, long/short mix and cash allocation are dynamic.
- Investment horizon is 12 months or longer.
- Monthly portfolio rebalance, with event-driven reassessment after material disclosures, earnings, corporate actions or news.
- The system evaluates financial statements, cash flow, debt, profitability, valuation, industry context, corporate events and current news.
- Every input must carry source, publication timestamp, retrieval timestamp and a reproducible snapshot/hash.

## Isolation from existing production systems

Do not change the existing signal collector, its cron-job.org trigger, Telegram signal delivery, existing virtual-trade statistics, or the current intraday scanner as part of this engine.

Use a dedicated package namespace:

```text
portfolio_engine/
  universe/
  data/
  fundamentals/
  news/
  analysts/
  scoring/
  portfolio_manager/
  execution/
  risk/
  reporting/
  storage/
  tests/
```

Use dedicated Supabase tables with the `ls_` prefix and additive migrations only. Do not reuse or mutate existing signal/virtual-trade tables.

## Research and decision process

1. Build the eligible MOEX share universe using official listing and instrument metadata.
2. Ingest issuer reports, official disclosures, financial statements, corporate events, industry data and recent news.
3. Enforce point-in-time correctness: information is eligible only after its actual publication timestamp.
4. Run independent analyst roles: financial quality, growth, valuation, industry, news/catalysts, balance-sheet deterioration and short thesis.
5. Keep score, confidence and data quality separate. A model score is not a probability of profit.
6. Require a coherent thesis and evidence for every long or short. High valuation alone is not a short thesis.
7. Portfolio manager selects positions and cash dynamically, accounting for liquidity, shortability, costs and portfolio-level exposures.
8. Persist the complete decision snapshot, model/prompt versions, source references and reasons for each action.

## Autonomous Finam execution

The engine must autonomously create, validate, submit and reconcile orders through the official Finam Trade API. No per-trade manual approval or Telegram confirmation is part of the target design.

Order lifecycle:
1. Read broker cash, positions, open orders and recent fills.
2. Reconcile local state against the broker before making any new decision.
3. Validate instrument mapping, trading permissions, lot size, quote freshness, market session and short availability.
4. Generate deterministic order intents with unique idempotency keys.
5. Validate buying power, cash, price collars, order size, portfolio exposure and daily turnover.
6. Submit supported order types using the current official Finam API contract.
7. Track acknowledgements, partial fills, rejects, cancellations and final fills.
8. Reconcile broker positions and cash after execution.
9. Never blindly retry when broker acceptance is uncertain. Stop new submissions and alert until state is reconciled.

No Finam order endpoint or live-trading switch may be implemented from guessed API schemas. Verify the current official gRPC/API contract and add integration tests before execution code is enabled.

## Automatic safeguards

These controls are automatic and do not require per-trade user approval:
- master live-trading switch, OFF by default during development and validation;
- equity-only allowlist and minimum-lot initial sizing;
- account, buying-power, cash and instrument permission checks;
- short availability and borrow/short-sale constraints where applicable;
- quote freshness, spread and market-session filters;
- price collars and supported order-type validation;
- maximum order notional, daily turnover, position count and portfolio exposure;
- idempotency and broker-side reconciliation;
- fail-closed behavior on stale/missing data, API errors, inconsistent state or failed reconciliation;
- emergency stop and automatic suspension after repeated execution faults;
- append-only audit log for all decisions and broker interactions.

After rollout gates are passed and live mode is deliberately enabled in deployment configuration, the system trades autonomously without asking for confirmation on individual orders.

## Infrastructure and scheduling

GitHub Actions can run tests, ingestion, daily analysis and scheduled portfolio tasks, but it is not a continuously running daemon and scheduled starts can be delayed. Do not claim continuous order supervision from Actions alone.

For unattended live execution, separate the portfolio engine from its runtime: use GitHub Actions for CI/deployment and scheduled research, and a continuously available execution runtime for broker reconciliation, order monitoring and recovery if Actions' scheduling guarantees are insufficient. Keep Finam credentials in the runtime's secret manager or GitHub Actions Secrets only for workflows that genuinely need them. Never put credentials in Git, logs, artifacts or Telegram.

The existing collector's cron-job.org schedule remains unchanged.

## Storage

Add dedicated tables only, for example:
- `ls_portfolios`
- `ls_instruments`
- `ls_fundamentals`
- `ls_news_events`
- `ls_agent_assessments`
- `ls_scores`
- `ls_positions`
- `ls_transactions`
- `ls_risk_snapshots`
- `ls_rebalances`
- `ls_experiments`
- `ls_audit_log`

Use migrations that are additive, repeatable and safe to apply. Keep immutable source snapshots and decision/audit records.

## Validation gates

1. Read-only Finam authentication, account identity and position reconciliation.
2. Verified MOEX universe and instrument mapping, including lot sizes and short permissions.
3. Point-in-time fundamental/news data quality checks.
4. Reproducible analyst assessments and portfolio targets in shadow mode.
5. Cost-aware historical validation with chronological splits and walk-forward tests.
6. Execution simulator tests for partial fills, rejects, timeouts, duplicates, restarts and uncertain broker acknowledgements.
7. End-to-end broker reconciliation and emergency-stop tests.
8. Live mode remains OFF until all gates pass.

A positive backtest or a successful authentication check alone is not sufficient to enable live trading.

## Reporting

Daily report: portfolio value, cash, positions, long/short exposure, orders, fills, costs, realized/unrealized P&L, thesis changes, data freshness and execution errors.

Monthly report: net return, benchmark comparison, drawdown, turnover, long/short contribution, sector concentration, cost attribution and decision quality.

## Non-goals

- No changes to the existing external signal collector or its delivery behavior.
- No futures or options in phase one.
- No per-trade manual confirmation.
- No automatic live trading during the build/validation stage.
- No claims of profitability without cost-aware out-of-sample evidence.
