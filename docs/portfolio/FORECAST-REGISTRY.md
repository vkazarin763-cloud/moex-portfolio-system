# Forecast register: prospective hypotheses only

This research module freezes the first actual intake timestamp, exact forecast
artifact SHA, exact source artifact SHA, scope, model version, target period,
case, and forecast parameters/source references carried in record metadata.
It does not train a model, make trades, set weights, rank stocks, or verify profit.

## Register a new baseline

```bash
python -m portfolio_engine.fundamentals.forecast_registry \
  --forecast portfolio-forward-scenarios.json \
  --source-artifact held-evidence-ledger-reviewed.json \
  --output forecast-registry.json \
  --evaluation forecast-evaluation.json
```

All forecasts must be explicitly `explicit_hypothesis_not_forecast`, with
actual first intake strictly before the target period starts (no backdated
or in-period evaluation). Date-only source observations use day-level
chronology; same-day dates are not treated as verified intraday timestamps.
The registry independently hashes each intake and every source artifact.
An exact semantic replay does not add a row or change the first timestamp.
Changing a value, scope-bound parameters, reference, or anchor under the same
identity is rejected. New hypotheses use a new cutoff/model version.

## Append and later evaluate

Keep the previous registry and its independently pinned SHA head (e.g. from a
trusted immutable version-control commit). Every new output is a *new* file.
Each appended event hashes the entire canonical record and the previous event.
A hash chain detects accidental modification relative to the trusted head; it
is not a signature and doesn't prove provenance without that independent pin.

```bash
python -m portfolio_engine.fundamentals.forecast_registry \
  --prior previous-registry.json --expected-prior-head TRUSTED_HEAD_SHA256 \
  --forecast later-forward-scenarios.json \
  --source-artifact later-reviewed-ledger.json \
  --output new-registry.json --evaluation new-evaluation.json
```

For actual observations use a research-only JSON file with `actual_records`
and a separate source-reviewed extraction artifact provided under
`--source-artifact`. Each actual row must match the forecast on exact issuer,
ticker, metric definition, unit, scope, and reporting dates. It must include
`status: primary_actual_reviewed`, decimal-string `actual`,
`source_document_sha256`, `source_url`, `source_locator`, `published_at`,
`observed_at`, `source_artifact_sha256`, and `source_json_pointer` locating
the exact same reviewed row within the independently hashed extraction artifact.
No observation can be accepted before the reporting period has ended. The
first observed actual remains frozen when a later published revision appears.
The source file and its document metadata must originate from a previously
reviewed primary disclosure extraction; this module does not independently
download or read the underlying PDF.

Errors are grouped by method/version, metric, case, exact scope and unit:
signed bias (hypothesis minus actual), MAE, RMSE, MAPE (zero actual excluded).
Scenario envelopes are arithmetic checks, not calibrated confidence intervals.
No mixing across units, no forecasts counted as realized trading returns,
no claim of independent samples or statistical significance. All pending
periods remain explicitly pending. An illustrative registry has a separate
genesis and cannot be promoted. Real mode never accepts a synthetic clock.

Input artifacts are bounded at 16 MB. Persistent retention and an external
trusted head require versioned storage; no credentials or real-trading state.
Upstream diagnostic workflow must retain old source records and explicitly
supply trustworthy extraction artifacts in the future; no invented actuals.
