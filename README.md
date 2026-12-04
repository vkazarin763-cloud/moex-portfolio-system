# MOEX External Signal Hub

A read-only collector and virtual-trading research system for externally published MOEX ideas.

## Scope
- Collect public signal posts and ideas; preserve original text, URL, author and publication time.
- Normalize LONG/SHORT ideas across short-, medium- and long-term horizons.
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
```

The first version provides the storage, parser and paper ledger. Public-source adapters are added incrementally and must preserve source links and publication timestamps. Scraping failures are recorded, not silently treated as an empty signal feed.

## Data policy
- Do not use candles dated before a signal's publication to open or score a virtual trade.
- A virtual entry requires a price observation at or after publication.
- Missing entry, stop, target or horizon is allowed; mark it as incomplete.
- Model-generated exits must be labeled separately from an author's stated exit.
- Deduplicate copies while retaining all source references.
- Report source performance only when enough independent, timestamped observations exist.
