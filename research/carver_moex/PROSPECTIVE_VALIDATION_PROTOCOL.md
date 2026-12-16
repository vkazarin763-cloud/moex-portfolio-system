# Carver MOEX temporal validation protocol

Status: frozen research evaluation protocol, not a trading authorization.

## Purpose and honest scope

The historical MOEX sample through 2026-12-14 has already been inspected during development. Therefore no historical slice can now be described as a genuinely untouched holdout. The practical primary check is a retrospective, causal walk-forward-style evaluation across multiple chronological market windows. Its purpose is to test whether conclusions survive different periods, not to manufacture a new independent sample.

A genuinely prospective holdout remains useful as a later confirmation, but it is supplementary. It is not necessary to wait six months or accumulate 126 new observations before continuing the current research.

## Audit execution

The read-only perpetual data-gate workflow is configured to run on pushes to this protocol path on the research branch. A successful workflow run is required before reporting refreshed figures.

## Primary historical evaluation

- Use the existing official MOEX histories for IMOEXF, CNYRUBF and USDRUBF.
- Evaluate the complete available history in chronological calendar half-year segments, retaining partial first and last segments and labelling their observation counts.
- Report each segment separately. Do not rely only on aggregate full-sample or OOS statistics.
- Keep the existing common OOS comparison window (2025-09-19 through 2026-12-14) as a secondary summary, not as an untouched holdout.
- For every segment, report cumulative normalized diagnostic P/L, daily volatility, Sharpe, maximum drawdown, observation count, funding coverage and missing-data checks. Reset segment drawdown at each segment boundary.
- Report all instruments, all four predeclared EWMAC rule-weight scenarios, all five candidate instrument-weight scenarios, and the complete 20-case execution-cost/funding stress grid. Do not select only the best combination.
- Compare consistency across periods: count positive/negative segments, identify common weak periods, and show sensitivity to transaction costs and funding.

## Causal walk-forward safeguards

- EWMAC forecasts use only current and prior observations.
- Forecast-diversification multipliers use only strictly earlier pooled instrument-week observations.
- Instrument correlations and IDM use the declared causal expanding estimator and existing smoothing convention.
- Subsystem positions use lagged forecasts and lagged volatility; funding/P&L is applied only on the applicable official MOEX settlement date.
- Rule weights, candidate instrument weights, universe, cost assumptions and methodology are fixed before evaluating the reported windows. They are sensitivity scenarios, not parameters selected by maximizing historical profit.
- Preserve raw inputs, forecast outputs, funding inputs, code revision and artifact checksum.
- The existing future-data perturbation test must continue to verify that changing observations after a cutoff does not alter metrics before that cutoff.

This is a causal historical simulation, not a claim that every period was unseen by researchers. Any parameter or methodology change based on these results must be documented and followed by a new evaluation; previously inspected periods remain development data.

## Frozen model and stress scenarios

- Instruments: IMOEXF, CNYRUBF, USDRUBF only.
- Signal family: six EWMAC rules (2/8, 4/16, 8/32, 16/64, 32/128, 64/256), price-change volatility normalization span 25, Table 49 scalars, forecast cap +/-20.
- Rule-weight scenarios: equal, fast tilt, slow tilt, short/long half. No winner is selected from historical profitability.
- Candidate instrument weights: 50/25/25, 33.3/33.3/33.3, 40/30/30, 60/20/20, 25/37.5/37.5. These remain diagnostics, not approved portfolio weights.
- Funding: official MOEX SWAPRATE with verified contract lot metadata.
- Execution costs: 0.5, 1, 2, 3 and 4 ticks per execution side.
- Funding multipliers: 1.0 (base), 0.5, 0.0 and -0.5 (mechanical counterfactual only). Negative funding is a stress test, not a forecast.

## Reporting limitations

Primary P/L remains normalized diagnostic P/L at the existing 1-RUB daily cash-volatility target. It is neither account return nor executable contract P/L. Do not infer profitability from normalized units. Real spreads, exchange fees, taxes, financing, margin and market impact remain limitations unless separately measured.

Historical results already seen are not an independent holdout. A future prospective confirmation may be reported as it accrues, but there is no 126-observation waiting gate for the historical evaluation and no interim prospective score should be used to tune the model.

## Change control and safety

- Any change to rules, weights, universe, data handling or cost assumptions must be recorded. Do not silently revise the frozen scenarios after seeing their results.
- No real orders, broker connections, production scanners, Telegram workflows, secrets, cron jobs or live-trading settings may be changed.
- No capital allocation, executable contract sizing or live trading is authorized.
- PR #220 remains draft, open and unmerged.
