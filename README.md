# MOEX Portfolio Research System

This repository contains two isolated systems: the legacy read-only external-signal collector and the separate long-horizon fundamental portfolio engine under `portfolio_engine/`.

## Scope
- Collect public signal posts and ideas; preserve original text, URL, author and publication time.
- Normalize LONG/SHORT ideas into intraday, short-, medium- and long-term horizons; unknown horizons remain unset.
- Never discard incomplete ideas: archive them with missing fields and parsing notes.
- Track virtual trades only from prices observed after publication.
- Keep source-reported outcomes separate from standardized simulated outcomes.
- The separate `portfolio_engine/` is explicitly allowed to access the dedicated Finam experiment account and place real-money equity orders autonomously once its rollout gates are passed and live mode is enabled.

## Safety boundaries
- The legacy `signal_hub` collector remains read-only: it does not place broker orders or manage the long-horizon portfolio. Its virtual prices are research evidence, not executable quotes.
- The isolated `portfolio_engine/` package owns the separate long-term equity experiment. It must use dedicated `ls_*` storage and must not change the legacy collector, Telegram delivery, virtual-trade ledgers or their schedules.
- Real-money trading is an intended capability of `portfolio_engine/`, not prohibited by this repository. The engine may autonomously submit real equity orders on the dedicated Finam experiment account without per-trade manual approval after the Finam API adapter, account mapping, reconciliation, idempotency, safeguards and end-to-end tests are verified and live mode is explicitly enabled. Until then, live execution must remain OFF and fail closed. No credentials belong in source, logs or artifacts.

## MVP commands
```bash
python -m pip install -r requirements.txt
python -m signal_hub.cli init
python -m signal_hub.cli ingest-text --source smart-lab --url https://smart-lab.ru/allsignals/list/ --text "SBER LONG среднесрок"
python -m signal_hub.cli report
python -m signal_hub.cli sync-finam  # requires FINAM_API_SECRET
```

The legacy signal collector includes public-source adapters, SQLite storage, a virtual-trade ledger and a read-only Finam Trade API market-data adapter. Its Finam quote synchronization is separate from the portfolio engine's dedicated account and execution integration. Real order placement, when enabled after the portfolio-engine rollout gates, belongs only to `portfolio_engine/` and must never be added to the legacy collector.

## Test-only source research\n\nBCS Express public trading recommendations can be collected separately with `python -m signal_hub.cli collect-bcs-research`. This command writes to `data/source_research.sqlite3`, not the main signal ledger. These observations are research-only and are not eligible for scoring, independent-source confirmation, virtual trades or Telegram notifications. It is not part of the scheduled public collector.\n\nHorizon labels are: `intraday` (within the trading day), `short` (a few days), `medium` (weeks), and `long` (months or longer). The parser assigns a horizon only when the author's wording supports it; otherwise it remains unset. Virtual-trade time safeguards remain separate: intraday 8 hours, short 3 days, medium 5 days, long 20 days; unspecified horizons retain the existing 24-hour safety cap.\n\n## Data policy
- Do not use candles dated before a signal's publication to open or score a virtual trade.
- A virtual entry requires a price observation at or after publication.
- Missing entry, stop, target or horizon is allowed; mark it as incomplete.
- Model-generated exits must be labeled separately from an author's stated exit.
- Deduplicate copies while retaining all source references.
- Report source performance only when enough independent, timestamped observations exist.


## T-Pulse public research (manual, isolated)

Run `python -m signal_hub.cli collect-tpulse-research --limit 50` to archive the publicly rendered first page of T-Bank Pulse. The collector reads the public server-rendered page only; it does not log in, call hidden/authenticated APIs, or inspect closed-channel content. It stores all readable public posts in `data/tpulse_research.sqlite3`, preserving author, post URL, publication timestamp and original text. Posts with a recognized MOEX instrument and an explicit direction/trading-intent marker are counted as candidates for manual review; this is not a validated signal classification.

The manual GitHub Actions workflow uploads the isolated SQLite archive and collection summary. It is not scheduled and does not connect to the main signal ledger, scoring, independent-source confirmation, virtual trades, or Telegram. The first public feed page can be incomplete when the feed reports additional pages; the summary marks this as `partial_feed`. No claims are made about unseen pages.
