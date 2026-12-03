# Recurring OHLCV pattern event study

## Purpose
Discover whether fixed, explainable price events have repeatable conditional forward returns on MOEX. This is an event study, not a strategy or portfolio backtest. It does not create new agents and does not change any execution or paper-trading path.

## Fixed event families
The first pass preregisters close-location extremes, unusually large candle bodies, inside bars, outside-bar rejection, opening gaps with continuation/fade, volume shocks with candle direction, and three-bar exhaustion. Definitions and direction hypotheses are fixed in code before outcomes are evaluated.

## Evaluation
- Signal is known only after a completed daily bar.
- Entry is the next session open; exits are the close after 1, 3, 5, or 10 sessions.
- LONG and SHORT hypotheses are evaluated independently.
- Entry plus exit cost sensitivity is 5, 10, and 20 bps per side.
- Train and validation are chronological; candidates are screened on validation expectancy and cross-instrument breadth only.
- 2026 is untouched diagnostic data and must not be used to select candidates.
- Events with holding periods crossing split boundaries are excluded.

## Interpretation and promotion
Overlapping events are not independent portfolio trades. Mean event expectancy is not CAGR. A promising event must subsequently pass a separate portfolio backtest with realistic exposure, turnover, drawdown, costs, and robustness across instruments and years. The target remains at least 15% annualized net return on independent evidence; no candidate is assumed to qualify.

## Data and safety
Uses the existing persisted daily candle release only; no candle download. Reports data coverage and limitations. Read-only, no broker credentials, no orders, no live trading, and no changes to main.
