# Prospective Carver MOEX validation protocol

Status: preregistered research protocol, not a trading authorization.

## Purpose

The historical sample currently ends on 2026-12-14. The existing cost/funding grid, OOS summaries, and half-year diagnostics have already been inspected. They are therefore not an untouched independent holdout. This protocol defines a genuinely prospective evaluation window using only observations that become available after the frozen cutoff.

## Frozen cutoff and evaluation window

- Historical information cutoff: 2026-12-14 (inclusive).
- Prospective evaluation begins: first subsequent official MOEX settlement/session observation available after the cutoff.
- Minimum evaluation length: 126 valid daily observations per instrument, with a target duration of at least six calendar months.
- No interim performance-based parameter, weight, universe, cost, or methodology changes during the evaluation window.
- If the observation count or funding coverage is insufficient, report the test as incomplete rather than extrapolating.

## Frozen research universe and signal construction

- Instruments: IMOEXF, CNYRUBF, USDRUBF only.
- Signal family: six EWMAC rules (2/8, 4/16, 8/32, 16/64, 32/128, 64/256), price-change volatility normalization with span 25, Table 49 scalars, forecast cap +/-20.
- Forecast combination: four predeclared rule-weight scenarios (equal, fast tilt, slow tilt, short/long half) with causal pooled weekly FDM; no scenario is selected by historical profitability.
- Forecast and volatility inputs remain lagged as implemented in the research diagnostic.
- Instrument risk weights remain sensitivity scenarios only: 50/25/25, 33.3/33.3/33.3, 40/30/30, 60/20/20, 25/37.5/37.5.
- IDM continues to use the declared causal expanding correlation estimator and its existing smoothing convention. No scenario-specific re-optimization.
- Funding uses official MOEX SWAPRATE observations and verified contract lot metadata.

## Frozen stress grid

Run every combination, without selecting a winner:
- Execution cost: 0.5, 1, 2, 3, and 4 ticks per execution side.
- Funding factor: 1.0 (base), 0.5, 0.0, and -0.5 (mechanical counterfactual only).
- Report each combination separately. The negative funding factor is a stress test, not a funding forecast.

## Evaluation and reporting

- Primary reporting: normalized diagnostic P/L at the existing 1-RUB daily cash-volatility target, clearly labelled as neither account return nor executable contract P/L.
- Report all instruments, all rule-weight scenarios, all candidate instrument-weight scenarios, and the complete cost/funding grid.
- Report cumulative normalized P/L, daily volatility, Sharpe, maximum drawdown, observation count, funding coverage, and missing-data checks.
- Compare prospective results with the already observed historical diagnostics, but do not pool the prospective holdout into the historical development sample for parameter selection.
- Preserve daily raw inputs, forecast outputs, funding inputs, code revision, and artifact checksum for reproducibility.
- Do not infer profitability from normalized units. Real spreads, exchange fees, taxes, financing, margin and market impact remain limitations unless separately measured.

## Change control and safety

- Any change to rules, weights, universe, data handling, or cost assumptions during the window invalidates the untouched-holdout claim. Record the change and restart the prospective window from a new cutoff.
- No real orders, broker connections, production scanners, Telegram workflows, secrets, cron jobs, or live-trading settings may be changed.
- No capital allocation, executable contract sizing, or live trading is authorized by this protocol.
- PR #220 remains draft and must not be merged.

## Current status

The protocol is frozen at the 2026-12-14 historical cutoff. The prospective test cannot be scored until sufficient new official MOEX observations accrue. Historical results already inspected before this protocol are development diagnostics, not the independent holdout.
