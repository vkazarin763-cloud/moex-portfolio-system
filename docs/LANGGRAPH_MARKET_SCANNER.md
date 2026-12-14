# LangGraph independent market scanner

This experiment is isolated from the existing collectors, AI signal pipeline,
Telegram delivery, and virtual-trade ledgers.

## First milestone: Finam universe discovery

The manual-only workflow `.github/workflows/langgraph-market-scanner.yml`
uses the existing read-only `FinamMarketData` adapter and its active instrument
directory. LangGraph coordinates the discovery and summary nodes.

It currently enumerates verified MOEX stocks (MIC `MISX`) and futures
(MIC `RTSX` / `RUSX` with Finam future metadata). Options are excluded.

This first milestone deliberately does **not** request quotes or candles, call
an AI model, create trade plans, send Telegram messages, or open virtual trades.
It produces an artifact listing the verified universe. It is a framework and
instrument-discovery smoke test, not yet a market-signal scanner.

## Next stages

1. Add bounded H1/D1 history retrieval for the discovered universe, excluding
   unfinished candles and rejecting stale or incomplete data.
2. Implement original deterministic candidate discovery (momentum, volatility,
   volume and breakout features) without copying the fixed 44-stock pilot.
3. Add LangGraph research roles and connect only configured AI providers.
4. Add independent skeptical review and deterministic risk/plan validation.
5. Connect a separate shadow journal only after the scan and plan tests pass.

The workflow is manual-only and read-only. No schedule, Telegram delivery,
persistent trading state, or real order capability is added.


## Instrument quarantine and stop-list

The independent scanner maintains `moex.research_agent_instrument_stoplist` separately from the normal collectors.

- A stale, one-sided, invalid, or liquidity-failing quote creates a 6-hour quarantine; transient quote API errors use a 30-minute quarantine.
- Three eligible failures in distinct scanner runs within seven days promote the instrument to a permanent stop-list entry.
- Permanent entries are skipped before historical-data requests and AI review. They require manual review; they are not automatically removed.
- A fresh two-sided quote that also passes the existing spread and H1 activity gates removes a temporary quarantine.
- API/network errors are temporary evidence only and do not count toward permanent exclusion. Missing Finam symbols are eligible evidence, but still require repeated observations.
- The scanner reports active entries, skips, new quarantines, permanent exclusions, and recoveries in each run artifact.

This policy applies only to the independent LangGraph scanner. It does not change ordinary collectors, schedules, Telegram delivery, virtual ledgers, or order execution. No real orders are enabled.
