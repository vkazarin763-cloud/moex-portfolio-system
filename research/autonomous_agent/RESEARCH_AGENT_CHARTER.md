# Autonomous MOEX Strategy Research Agent

## Purpose

Replace repeated manual research sessions with a bounded autonomous research loop that discovers, formalizes, tests, rejects, and ranks trading hypotheses. The agent's job is to find robust net-of-costs trading edges, not to maximize backtest Sharpe or produce more audit reports.

This is a research-only system. It never submits broker orders, creates executable positions, touches production scanners, Telegram delivery, virtual-trade ledgers, cron-job.org, secrets, or broker connections.

## Product outcome

On each scheduled research cycle, the agent should produce a short decision report:

- New hypotheses investigated.
- Strategies promoted to the next research stage.
- Strategies rejected, with the economic reason (not just a failed test).
- Best currently surviving candidates and their evidence.
- What the agent will investigate next.

The user should not need to approve every experiment or manually start each run.

## Autonomous loop

1. **Discover**: collect candidate ideas from public papers, books/resources, exchange microstructure observations, and documented strategy repositories. Store source URLs and concise evidence. Do not copy unverified claims as facts.
2. **Formalize**: turn each idea into an explicit, versioned strategy specification: instrument universe, signal, entry, exit, holding rules, sizing convention, data requirements, and expected market mechanism.
3. **Pre-register**: record the hypothesis, baseline, evaluation periods, costs, and rejection criteria before running the experiment. No parameter fishing after seeing results.
4. **Backtest**: use causal time alignment, walk-forward evaluation, realistic contract metadata, funding/roll treatment where applicable, commissions, spread/slippage scenarios, and contract constraints.
5. **Compare**: run the candidate against simple baselines on the same instruments, dates, risk normalization, and cost assumptions.
6. **Diagnose**: explain results through trade-level contributions, turnover, holding time, exposure, regime dependence, concentration in top trades, and cost sensitivity. Do not create standalone audits unless they answer a strategy question.
7. **Decide**: promote, reject, or retain as inconclusive using fixed gates. A weak candidate is archived with its failure reason; it is not repeatedly retuned.
8. **Learn**: use prior outcomes to avoid duplicate hypotheses and prioritize unexplored mechanisms. The agent may propose new hypotheses but may not silently change a registered experiment.

## Research stages and gates

- **Idea**: source and economic rationale recorded.
- **Specified**: rules are deterministic and implementable without subjective interpretation.
- **Screened**: basic data sufficiency and causal backtest completed.
- **Walk-forward**: evaluated across multiple chronological periods and instruments.
- **Cost stress**: survives predeclared realistic and adverse cost assumptions.
- **Robustness**: not dependent on one instrument, one regime, or a tiny number of exceptional trades.
- **Paper observation**: optional shadow signals only, with no broker connectivity or real orders.

Promotion requires positive net expectancy after base costs, superiority or a defensible diversification benefit versus a simple baseline, and acceptable drawdown/concentration under stress. Thresholds must be declared in configuration before a batch begins. No strategy is called profitable solely because its best parameter set has the highest Sharpe.

## Strategy families to explore

Start broad, not limited to Robert Carver:

- Trend following: time-series momentum, moving-average families, breakouts, channel exits.
- Mean reversion: only where a plausible market mechanism and realistic execution exist.
- Carry and funding: explicit separation of price alpha and funding contribution.
- Volatility and regime-conditioned approaches.
- Cross-instrument relative value and diversification.
- Session, liquidity, and market microstructure effects where free public data supports valid tests.

Carver EWMAC remains one candidate family and a useful reference, not the default winner.

## Data policy

- Prefer free public MOEX ISS data and official contract specifications.
- Preserve raw source data, timestamps, contract identifiers, tick size/value, lot size, expiry, and funding fields.
- Never silently forward-fill missing prices or funding.
- Model spread and slippage as scenarios when historical order-book data is unavailable; label them as proxies.
- Do not use paid feeds or services without explicit user approval.
- Avoid survivorship and look-ahead bias; preserve point-in-time instrument universes where possible.

## Evaluation rules

- All signals and sizing inputs must be available before the simulated execution interval.
- Compare strategies using the same sample, universe, normalization, and cost model.
- Separate price P/L, funding/carry, commissions, spread/slippage, and other omitted costs.
- Report both portfolio and instrument-level outcomes.
- Report CAGR only when capital and margin assumptions are defensible. Otherwise report normalized returns and explicitly say they are not account returns.
- Use block/bootstrap or regime-aware resampling for uncertainty; do not treat daily observations as independent.
- Stress gaps, consecutive losses, margin changes, liquidity deterioration, and cost increases.
- Track performance concentration: top 1, 3, and 5 trades; best/worst calendar segments; and leave-one-instrument-out results.
- If evidence is insufficient, report inconclusive rather than forcing a winner.

## Agent architecture

- `discovery/`: source collection and idea extraction.
- `hypotheses/`: versioned strategy specifications and pre-registration.
- `data/`: reusable public market-data adapters and immutable raw snapshots.
- `engine/`: common causal backtest interface and execution-cost model.
- `experiments/`: deterministic experiment runner and result store.
- `evaluation/`: promotion gates, trade-level diagnostics, and comparisons.
- `memory/`: deduplication, prior outcomes, source provenance, and experiment history.
- `reports/`: concise daily/weekly research summaries.
- `scheduler/`: unattended bounded runs with time, API, and compute budgets.

An LLM is useful for source discovery and proposing/formalizing hypotheses. Deterministic Python code must own calculations, backtests, risk metrics, and promotion decisions. The agent must not be allowed to edit its own evaluation gates or alter past experiment definitions.

## Autonomy and safety boundaries

- Read-only with respect to live trading and production systems.
- No broker API, order placement, account access, executable position sizing, or real-money recommendations.
- No automatic merge to the default branch.
- No paid model/API/data usage without explicit approval.
- Use a configurable provider interface. Start with deterministic discovery and local calculations; add an LLM provider only when an approved provider and budget are configured.
- Every run has bounded runtime, request count, and experiment count.
- Failed data fetches or malformed inputs stop the affected experiment; they do not produce fabricated results.
- Preserve experiment manifests and results so a restart does not repeat completed work.

## First implementation milestone

Build a useful vertical slice, not another framework of checks:

1. One autonomous run reads existing MOEX daily data and official funding.
2. It creates a fixed, pre-registered exploratory batch of 25 close-only hypotheses across momentum, breakout, moving-average, mean-reversion, oscillator, and volatility-scaled families. The batch is a discovery screen, not 24 independent proofs; multiple-testing risk must be reported.
3. It runs each candidate and simple baselines through one shared cost-aware engine.
4. It exports trade-level records and a ranked report with reasons for rejection/promotion.
5. It stores completed experiment IDs and does not rerun duplicates.
6. A scheduled workflow starts the agent unattended, with manual dispatch available for debugging.

The first milestone must answer: **which distinct trading ideas, if any, show repeatable net-of-costs advantage on MOEX, and why?** A wider batch must not be used to crown a winner from one sample: require independent chronological periods, instrument-level replication, and multiple-testing-aware validation before promotion.

## Explicit non-goals

- More generic audit layers and tests that do not change a trading decision.
- Optimizing dozens of parameters against the same historical sample.
- Selecting the best backtest by Sharpe alone.
- Claiming the historical sample is an untouched holdout after it has been inspected.
- Capital sizing, live signals, broker execution, or real trades.
- Replacing the existing draft PR #220 or merging it.
