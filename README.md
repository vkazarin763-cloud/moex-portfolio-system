# MOEX Long-Term Fundamental Portfolio

This is the focused rebuild of the MOEX portfolio project. Research horizon: 12+ months. Initial scope: MOEX equities, listing levels 1–3, dynamic portfolio size and long/short research allocation. Futures, options, intraday scanners and external trade-signal collection are archived.

## Current phase

- MOEX ISS and Finam data retrieval; no broker order submission.
- Verified issuer identity, point-in-time financial statements, news evidence and quote-independent fundamental quality research.
- Fresh prices are required for valuation and executable trade checks, not for basic company-quality research.
- Supabase is reserved for validated research evidence and virtual portfolio records. Dry runs do not persist data.
- Real orders are disabled. The research workflows do not place, cancel or modify broker orders.

## Run

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s portfolio_engine/tests -v
```

GitHub Actions: isolated tests on the rebuild branch; manual data-only research and manual Supabase diagnostic. No recurring schedule is enabled during the rebuild. The Supabase lifecycle diagnostic uses disposable synthetic rows and should only be run intentionally.

## Archive and migration

The complete previous main tree is preserved in [archive/pre-fundamental-reorganization-2026-12-19](https://github.com/vkazarin763-cloud/moex-portfolio-system/tree/archive/pre-fundamental-reorganization-2026-12-19). The original fundamental-engine draft is preserved in [archive/fundamental-engine-before-reorganization-2026-12-19](https://github.com/vkazarin763-cloud/moex-portfolio-system/tree/archive/fundamental-engine-before-reorganization-2026-12-19). Existing historical ledgers and experiments are retained there, not imported into the new portfolio statistics.

See [engine documentation](portfolio_engine/README.md) and [rollout specification](docs/PORTFOLIO_ENGINE_AUTONOMOUS_EXECUTION.md). Previous documentation describes intended future features, not verified production readiness.

Milestone: obtain actual source-backed financial statements and first defensible fundamental quality scores before portfolio construction or scheduled operation.
