# MOEX Strategy Researcher (isolated research)

The main paper observation is frozen through 2027-01-05 at `88b5a9490efaecde58b9b5acbdc64f9ea5f61fbf`. Its late signals must remain late. Do not copy model fills from missed observation windows, change its archive, or run the old GitHub timer alongside a VPS copy of the same experiment.

The earlier daily-discovery archive (`experiment/multi-timeframe-research` at `3dd037f99aecb8bfcfdad0b70b8aa2e77abf5ed6`) tested five fixed portfolios; none cleared even a 10% annual sensitivity hurdle. Its price-action pool is a useful hypothesis source, not a validated strategy. This new isolated module accepts bounded declarative JSON hypotheses (no AI-created executable code), deduplicates by rule fingerprint, and evaluates causal next-session-open models with cash and explicit cost stress. D1 LONG only initially; SHORT/futures/intraday require separately validated costs, borrow/contract sizing, and session handling. Results cannot authorize trading or automatic promotion. The historical archive has calendar/corporate-action/survivorship issues and was already studied, so all results are exploratory. Use genuinely future paper observations for independent evidence.

## Next gates before VPS

1. Run isolated archive CI and verify the data fingerprint; if unavailable or invalid, report missing data instead of inventing returns. Audit cost assumptions and calendar.
2. Implement a persistent append-only candidate queue and versioned daily hypothesis generation: bounded batch, rule deduplication, record provenance/idea rationale and registration time, register before unseen data. Codex/Dot can supply proposals as JSON; no OpenAI API key or paid model on the VPS is assumed. The engine is deterministic, not an AI model.
3. Implement timestamped paper observation separate from backtest, reject gaps/stale bars and missed entry windows; observe future quotes only. Preserve old frozen study. Implement local SQLite event ledger, restart tests, cost/quote validity, health status.
4. Install isolated standard-library observer with systemd non-root service and strict resource caps after measuring available VPS CPU/RAM/disk. No shared production environment, no broker order APIs. Test a read-only shadow session and rollback; disable duplicate timer only after verified replacement and preserve history.

This initial module implements steps of archive triage and schema validation, not live VPS operation.
