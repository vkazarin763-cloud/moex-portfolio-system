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
