# Compact daily news-event collection

**Deployment:** `main` (read-only collector and weekday schedule)  
**Status:** read-only collection design; no trading strategy approved.

## Why this replaces broad candle downloads

The previous probe downloaded up to a week of M1 and M5 candles for every instrument. That is wasteful for an event study. This collector instead:

1. Retrieves the last 1 day of Finam news (manual runs may request 1–2 days).
2. Selects only news items whose linked instrument symbol matches AND whose title explicitly mentions the company/ticker.
3. Caps selected events at 5 per instrument per run (configurable 1–10).
4. Requests only M5 candles from 10 minutes before to 65 minutes after each selected publication.
5. Saves the original news version and compact event window as separate JSON evidence files.
6. Uploads each daily run as a 90-day GitHub Actions artifact.

At the default cap, the maximum is 40 event-window requests per weekday run, rather than downloading a full week of M1/M5 candles for eight instruments. The actual count is usually lower.

## Schedule and retention

Workflow: `.github/workflows/finam-news-event-windows.yml`  
Runs at 15:20 UTC Monday–Friday and can also be started manually. Daily artifacts are retained for 90 days. No candle history is bulk-downloaded or repeatedly reprocessed.

## Selection and caveats

- This is a conservative title-based relevance gate, not a complete Russian-language NLP classifier. It will miss relevant stories where the company is not named in the title.
- It requires both Finam's linked ticker and an explicit title mention to reduce false attribution.
- Event windows use source `published_at`. Historical `received_at` is not a live-arrival timestamp.
- The collector preserves source/id/version and original payload for later correction/deletion handling.
- M5 bar prices are research proxies, not executable bid/ask fills. Costs, spread, latency and slippage remain unmodelled until separately measured.
- If the news endpoint returns a remaining cursor after 50 pages, the sample is incomplete and is flagged in summary.

## Safety

Read-only Finam endpoints only: authentication, news history, and instrument bars. No account, order, position, or execution endpoints. No live trading, Telegram signals, or broker actions.

## Next analysis

Accumulate daily event artifacts, deduplicate by source/id/version, then compute LONG and SHORT separately against matched non-news windows. Do not claim an edge until there are enough independent events across multiple instruments and market regimes.
