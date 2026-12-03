# Adaptive Strategy Discovery Policy

**Status:** design contract; research-only. This document does not enable portfolio allocation or trading.

## Objective

Build a system that can discover strategies broadly, identify market conditions in which they may work, and select among independently validated candidates. The system must be allowed to conclude **NO TRADE**. It must not be forced to choose the least-bad candidate.

## Two separate gates

### Gate A — Open-ended research discovery

The discovery process must not be restricted to the current strategy catalogue or to strategies that resemble Donchian, SMA, RSI, or ATR.

It may propose:
- new indicators, feature combinations, transformations, and statistical methods;
- trend-following, mean-reversion, breakout, volatility, relative-value, cross-sectional, event-aware and hybrid hypotheses;
- LONG, SHORT, market-neutral, and cash/no-position hypotheses;
- different holding periods and instrument universes;
- regime-conditional rules and ensembles;
- simple rules as well as more complex models, provided their inputs and timing can be audited.

A candidate is not rejected merely because it is novel, unconventional, has a negative full-sample result, or is not in the current catalogue. A negative result is recorded with its tested universe, dates, regime, assumptions, and limitations. A hypothesis may be archived and revisited when new data or a different regime becomes available.

The discovery process must still obey non-negotiable research hygiene:
- only sourced, timestamped data; no fabricated or silently forward-filled market observations;
- explicit signal timestamp and executable decision timestamp;
- no future leakage, survivorship leakage where avoidable, or use of revised data unavailable at decision time;
- deterministic reproducibility: code/version, parameters, data range, seed where relevant;
- explicit treatment of missing data, corporate actions, costs, turnover, and exposure;
- separate hypothesis generation from final evaluation; no repeated tuning on the final holdout;
- log every tested hypothesis, including failed variants, to expose multiple-testing and selection bias;
- when many candidates are screened, use an untouched final holdout and suitable multiple-comparison controls (for example, false-discovery-rate procedures or reality-check-style tests where assumptions fit); never treat the best result from a large search as unbiased evidence.

### Gate B — Independent evidence and eligibility

A candidate may move to a research shortlist only after:
1. schema and data-quality validation;
2. chronological walk-forward or nested time-series validation;
3. realistic fees, slippage, turnover, and position/exposure accounting;
4. comparison with relevant simple baselines and fair random/placebo controls;
5. parameter-neighbourhood and cost sensitivity checks;
6. instrument and market-regime concentration analysis;
7. drawdown, tail-loss, and stability review;
8. independent reproduction by the Portfolio System.

A good score on one metric or one period is not sufficient. A candidate that fails a gate is not erased: it remains labelled with the exact failure and can be re-tested only under a documented new hypothesis or new data.

## Adaptive selector

The selector is itself a strategy and must be tested as one.

At each decision timestamp it may use only information available at that timestamp to estimate a small set of interpretable market-state features, for example:
- trend direction/strength and cross-sectional breadth;
- realized volatility and volatility-of-volatility;
- dispersion/correlation and liquidity proxies;
- recent market stress and drawdown state.

The selector chooses only among candidates with evidence applicable to the current state. It must:
- use regime-specific, out-of-sample evidence rather than full-sample hindsight;
- include uncertainty and sample-size checks;
- prefer stable, simple candidates when evidence is statistically indistinguishable;
- limit unnecessary switching and account for switching costs;
- permit cash / NO TRADE when no candidate has sufficient evidence;
- keep a complete decision log: timestamp, observed state, eligible candidates, rejected candidates and reasons, chosen candidate, confidence, and expected exposure.

Do not hard-code a fixed small number of strategies or permanently freeze a catalogue. The catalogue is extensible and versioned. However, the selector may not promote a newly discovered candidate directly into any production process.

## Exploration without contaminating evaluation

Maintain three distinct collections:
- **Hypotheses:** all ideas, including untested and weak results.
- **Research shortlist:** candidates that passed initial data and methodological checks, with evidence labels and known weaknesses.
- **Eligible candidates:** candidates independently reproduced and validated for a specific universe, horizon, and regime scope.

Never delete failed hypotheses merely to make the catalogue look successful. Do not rank candidates by in-sample return. Keep failed, promising, and inconclusive results visible.

## Evidence labels

Use explicit labels rather than a single opaque score:
- `UNTESTED`
- `DATA_INVALID`
- `INSUFFICIENT_EVIDENCE`
- `FAILED_BASELINE`
- `REGIME_DEPENDENT`
- `PROMISING_NEEDS_REPLICATION`
- `INDEPENDENTLY_REPRODUCED`
- `ELIGIBLE_FOR_PAPER_EVALUATION`

These labels describe evidence, not a forecast or guarantee of profit. Even an eligible candidate remains research/paper-only until a separately reviewed decision changes the project boundary.

## Initial implementation sequence

1. Preserve the existing TradingAgents handoff and independent validator as the agent-to-portfolio research boundary.
2. Add a hypothesis registry that stores both successful and unsuccessful research, including provenance and evidence labels.
3. Add a regime-feature dataset with point-in-time timestamps and data-quality reporting.
4. Add a walk-forward selector baseline with a NO TRADE state and switching-cost accounting.
5. Compare the selector against buy-and-hold, always-on single strategies, equal-weight candidate ensembles, and regime-blind selection.
6. Evaluate selector performance on untouched chronological periods; report per-window results, not only pooled metrics.
7. Only after independent replication, consider paper evaluation. No live trading or broker integration is in scope.

## Current exclusions

- No live orders, broker credentials, or execution adapter.
- No automatic strategy promotion based on AI judgement.
- No fixed cap on the number or type of hypotheses.
- No claim that regime classification can reliably predict every market state.
- No requirement that the system always hold a position.
