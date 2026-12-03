# Per-trade exits and risk/reward research

## Purpose
Add independently testable, per-position exit mechanics while keeping the existing portfolio and entry signals unchanged as the control. This stage is research-only; it does not change the live system (none is enabled) and cannot promote a strategy.

## Planned comparison
A. Existing baseline exit/rebalance logic, unchanged.
B. Individual ATR stop + fixed R-multiple target.
C. Structural stop (prior swing low/high) + target derived from the same initial risk.
D. ATR trailing stop, with the initial protective stop retained.
E. Later extension: partial profit taking + trailing remainder, only after the simpler variants are validated.

Every variant must use identical entry timestamps, instrument universe, position caps, sizing, transaction-cost assumptions, and chronological windows. Only exit handling changes. Report LONG and hypothetical SHORT separately.

## Execution and OHLC rules
- Signal is known only after a completed daily bar. The baseline's existing close-based entry assumption is retained for apples-to-apples comparison; stop/target monitoring starts on the following bar.
- Stops and targets are evaluated against daily OHLC, not close alone.
- If both stop and target are touched in the same daily bar, assume the stop occurred first. This is conservative because daily OHLC cannot reveal intraday ordering.
- A gap through a stop fills at the worse opening price. A target gap is conservatively filled at the target.
- Costs apply on entry and exit. Reversals/position changes must charge the full turnover.
- Time exit remains an explicit separate rule; no silent extension of holding period.
- Trailing stops may tighten but never widen the protective stop.

## Risk/reward and probability
- Initial risk is entry-to-stop distance; reward is entry-to-target distance.
- Report planned R:R before entry, realized R multiple after exit, and net result after costs.
- TP-before-SL probability must be estimated only from already completed prior trades (walk-forward/expanding history), never from the trade's own future path.
- Use a minimum sample requirement (default 30 completed prior comparable trades). Below it, label probability and expected value INSUFFICIENT_HISTORY; do not manufacture a probability.
- Expected value in R units: p(TP first) * reward_R - (1-p) * risk_R - round-trip_cost_R.
- Report uncertainty and a conservative confidence bound alongside the posterior mean.

## Required validation
- Compare each variant against the unchanged baseline on the same entry signals.
- Use three chronological non-overlapping OOS windows, then a later untouched holdout if data permits.
- Report return, max drawdown, Sharpe, profit factor, win rate, average win/loss, expectancy, R multiples, trade count, exposure and turnover.
- Run costs at baseline, 2x and 3x; report sensitivity by instrument, regime, LONG/SHORT.
- Include random/timing controls where feasible and retain failed variants.
- No selection based on a single aggregate score; no auto-promotion.

## Current implementation boundary
`scripts/per_trade_risk_reward.py` provides tested primitives for ATR, per-trade stop/target levels, daily-OHLC exit simulation, conservative same-bar/gap handling, prior-only probability estimation, and net expected value. Portfolio-level integration and the A–E comparison workflow are the next step after these primitives pass CI.
