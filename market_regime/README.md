# MOEX Market Regime AI v1

Paper-only diagnostic, not an execution signal. No dependency on an LLM, account data, order interface, streaming subscription, or database. No changes to existing bots.

## Market snapshot
- Twelve verified liquid stocks from the existing Codex paper universe; basket median, NOT the official IMOEX return.
- One authentication, one quota check, at most 12 H1 candle calls. Preserve at least 40 remaining bar requests. No retries on authentication/rate limits. 28 calendar days used only as indicator warm-up; no optimization, replay or backdated trades.
- Use only closed and aligned main-session H1 bars from 10:00–18:00 MSK. At least 10 of 12 instruments with current and previous-session final bars, >=8 aligned baseline days of same-hour movements. Missing latest data, holidays outside known session, duplicate bars, stale snapshots or crossing the decision boundary => UNKNOWN.
- Modes: TREND_UP, TREND_DOWN, RANGE, PANIC, RECOVERY, HIGH_VOLATILITY, MIXED, UNKNOWN. Uses breadth, median return, relative size of movement, cross-sectional dispersion and prior session stress. Thresholds fixed exploratory rules, not validated alpha.
- Save observed-at time and candle end, coverage, label and metrics. No raw candles leave runner.

## Strategy regime attribution
`python -m market_regime.attribution --regimes regime1.json regime2.json --states state1.json state2.json` joins Codex PAPER ledger to a valid regime snapshot only if it was received before the virtual entry, at most 75 min earlier. Deduplicates intraday/final reports, excludes TEST, late, unresolved, missing evidence. Descriptive statistics, not trade authorization. No automatic strategy switching; a group with fewer than 20 closed observations is explicitly insufficient. Other bots need separate adapters and independently timestamped results before aggregation.

## Initial run
`python -m unittest market_regime.test_model -v`
A branch-only workflow performs offline tests; on 24 December 2026 explicitly triggered one-time diagnostic only between 11:00 and 18:59 MSK. No cron. The live action requires the exact one-shot launch commit message and existing Finam key as a secret. Do not print or expose credentials.
