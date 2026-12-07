# MOEX External Signal Hub

A read-only collector and virtual-trading research system for externally published MOEX ideas.

## Scope
- Collect public signal posts and ideas; preserve original text, URL, author and publication time.
- Normalize LONG/SHORT ideas into intraday, short-, medium- and long-term horizons; unknown horizons remain unset.
- Never discard incomplete ideas: archive them with missing fields and parsing notes.
- Track virtual trades only from prices observed after publication.
- Keep source-reported outcomes separate from standardized simulated outcomes.
- No broker account access, no order placement, no real-money execution.

## Safety boundary
This repository must not contain broker order, account, portfolio allocation or live execution code. Data collection is read-only. Virtual prices are evidence for research, not executable quotes.

## MVP commands
```bash
python -m pip install -r requirements.txt
python -m signal_hub.cli init
python -m signal_hub.cli ingest-text --source smart-lab --url https://smart-lab.ru/allsignals/list/ --text "SBER LONG среднесрок"
python -m signal_hub.cli report
python -m signal_hub.cli sync-finam  # requires FINAM_API_SECRET
```

The system includes public-source adapters, SQLite storage, a virtual-trade ledger and a read-only Finam Trade API market-data adapter. Set the GitHub Actions secret `FINAM_API_SECRET` to enable quote synchronization. This is a Finam Trade API credential, not an AI Screener MCP token. The code only calls session authentication and market-data quote endpoints; it does not call account, order or trading endpoints. If the secret is absent, public collection continues and price synchronization is skipped.

## Test-only source research\n\nBCS Express public trading recommendations can be collected separately with `python -m signal_hub.cli collect-bcs-research`. This command writes to `data/source_research.sqlite3`, not the main signal ledger. These observations are research-only and are not eligible for scoring, independent-source confirmation, virtual trades or Telegram notifications. It is not part of the scheduled public collector.\n\nHorizon labels are: `intraday` (within the trading day), `short` (a few days), `medium` (weeks), and `long` (months or longer). The parser assigns a horizon only when the author's wording supports it; otherwise it remains unset. Virtual-trade time safeguards remain separate: intraday 8 hours, short 3 days, medium 5 days, long 20 days; unspecified horizons retain the existing 24-hour safety cap.\n\n## Data policy
- Do not use candles dated before a signal's publication to open or score a virtual trade.
- A virtual entry requires a price observation at or after publication.
- Missing entry, stop, target or horizon is allowed; mark it as incomplete.
- Model-generated exits must be labeled separately from an author's stated exit.
- Deduplicate copies while retaining all source references.
- Report source performance only when enough independent, timestamped observations exist.
