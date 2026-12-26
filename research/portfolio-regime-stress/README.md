# Portfolio regime stress pilot
Research-only; no broker calls, holdings access, scheduler, automatic switching,
order path, portfolio weight mutations or main change. The adapter consumes the
exact Market Regime AI v2 snapshot from the original classifier (base commit
89e60eeb85011faa36ea692fe93e9bdb96528aa3; 22 instruments in four independent segments).
Generate fresh snapshots only through an existing authorized read-only observation
process. Closed-hour freshness and session timing are checked at decision time;
weekend and outside-session classification is unknown. A stale report is never
promoted to today's regime. Contradictory directions across segments are
labelled divergent, not combined into a market signal.

Input `exposures.json` is an explicit JSON array of unique IDs, group (equities,
metals, energy, fx) and signed `sensitivity_pct_nav`. These are assumed *linear
factor sensitivities*, not actual portfolio positions or inferred asset weights.
An exposure of 40 means a 5% group shock contributes 2 percentage points of NAV.
Currency up means foreign exchange priced in RUB rises (RUB weaker). Commodity
producers do NOT automatically inherit a metals or energy futures direction:
their exposures must be justified separately. Gross exposure can differ from net.
Mapping omitted/invalid is rejected. Fixed example shocks ±5% and ±1% are an
illustration, not calibrated VaR or expected return. An independent adverse 5%
shock on each group gives a second scenario. No transaction cost, investment
return, nonlinear payoff, correlations, financing or actual securities exposure
is estimated.

Run:
```
python -m portfolio_engine.fundamentals.regime_stress --regime regime-v2-report.json --exposures exposures.json --decision-at 2026-12-24T14:15:00+03:00
```
Use current observed decision time for actual diagnostics, not the snapshot
timestamp chosen retrospectively. CI uses synthetic observations and exposures,
not user holdings, actual quotes or any live credentials. The model is not a
long-term allocation rule or proof of trading edge. Before considering a real
portfolio context, produce separately verified factor exposures and a forward
evaluation comparing results against pre-specified controls. No automated
portfolio action is part of this module.
