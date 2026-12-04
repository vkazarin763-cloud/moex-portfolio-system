# News / Intraday Feasibility Gate

**Branch:** `experiment/news-intraday-feasibility`  
**Status:** source and data feasibility audit; no strategy, signal or trading mode approved.  
**Scope:** MOEX shares first; LONG and SHORT evaluated separately; research only.

## Decision

Start with a **news-reaction research pipeline**, not a live news bot and not a scalper. Keep scalping as a separate later experiment. The first gate is whether we can build a timestamp-faithful, sufficiently broad dataset at a cost that makes sense.

The strongest discovered starting point is Finam Trade API NewsService:
- `GET /v1/news/history` retrieves stored news for a required UTC publication-time interval.
- Supports filters by instrument symbols and source, page size up to 100 and cursor pagination.
- `GET /v1/news/sources` lists the sources actually available to the authenticated client.
- `SubscribeNews` streams new publications, corrections and deletions; it supports at most 24 hours of backfill.
- A `NewsItem` contains source/id/version, title, full text, original `published_at`, `updated_at` if known, URL, language, linked MOEX symbols, and a deletion flag.

Official references:
- https://api.finam.ru/docs/rest/
- https://api.finam.ru/docs/grpc/
- https://github.com/FinamWeb/finam-trade-api/blob/main/proto/grpc/tradeapi/v1/news/news_service.proto
- https://github.com/FinamWeb/finam-trade-api/releases

## Critical timestamp caveat

Do **not** treat historical `received_at` as the original real-time arrival time. The official protobuf contract says:
- For live subscription events, `received_at` is when the Finam news service received the news.
- For history, subscription backfill and GetNews, `received_at` is the time the response is formed.

Therefore, historical news can support an event study anchored to source `published_at`, but it does not by itself prove when a live trading process could first have seen that story. Do not backtest with historical `received_at` as if it were the original ingestion timestamp. In any live shadow collection, persist the actual local receipt timestamp separately and compare it with `published_at`.

Also preserve every news version. Corrections, deletions and moderation events must invalidate or update the prior record; do not silently keep only the latest corrected text and pretend it was known at the original publication time.

## Market-data feasibility

### Finam Trade API

Official bars endpoint: `GET /v1/instruments/{symbol}/bars`.
Documented history limits:
- M1: 7 days
- M5, M15, M30, H1, H2, H4, H8: 30 days
- Daily: 365 days
- Weekly, monthly, quarterly: 5 years

This is enough to test the API connection and build a live collector, but not enough by itself for a multi-year intraday historical event study.

Finam also documents current order book, latest quote and latest trades endpoints. Those are current snapshots/feeds, not a substitute for archived historical order-book data.

### MOEX ISS

ISS exposes market data, candles, trades, news and events. Anonymous market data is delayed; historical data and order books are subscriber-only. MOEX's published terms state that ISS data is for familiarization and that use to extract profit or for other commercial purposes requires an agreement with MOEX. Do not quietly use anonymous ISS data as the production or commercial data source for a profit-seeking trading service. Check the applicable agreement before using any ISS dataset beyond permitted research/inspection.

### Third-party minute archive lead

Market History advertises Russian MOEX stock 1-minute bars from 2011, across 672 symbols, and pricing from $5 per million bars. This is a vendor claim, not yet independently verified. Before any purchase, request/inspect a tiny sample and validate:
- exact timestamp semantics and timezone;
- session coverage, auctions and evening session;
- missing bars, duplicate bars and symbol history/delistings;
- corporate actions and price adjustments;
- survivorship bias;
- redistribution and trading-use rights;
- whether historical coverage really overlaps the Finam news archive.

Source: https://getmarkethistory.com/data/stocks/ru

## Recommended first implementation

1. **Credential/access check (read-only):** establish whether an authorized Finam Trade API key is available to this project. The previously used Finam AI Screener MCP connection is not proof that Trade API NewsService credentials are available. Never copy secrets into reports, issues or logs.
2. **News source inventory:** call `/v1/news/sources`; record the actual sources, languages, coverage and earliest/latest publication timestamps. Test a small interval and pagination. Measure linked-symbol coverage and proportion of unlinked items.
3. **News history sample:** collect a small recent sample for a liquid MOEX stock basket and the full available feed. Save raw JSON immutably with query interval, retrieval time and source/version metadata.
4. **Market-data sample:** compare Finam M1/M5 coverage with a small sample from a longer-history provider. Do not buy bulk data before this quality and licensing gate.
5. **Event-study baseline:** only after data passes validation, classify events into a small, pre-registered set (earnings/financial results, dividends/corporate actions, management/company events, sanctions/regulatory/legal, analyst/rating changes, macro/CBR). Use only information present in the specific version at that timestamp.
6. **Reaction windows:** measure price/volume response at 1, 5, 15, 30 and 60 minutes after publication, plus conservative execution delays. Separate LONG and SHORT. Compare with matched non-news controls and ordinary intraday volatility.
7. **Costs and execution:** include spread, commissions, slippage and realistic entry timing. A close-to-close move is not a fill. Use bid/ask or tick data if available; otherwise clearly label the test as a bar-based proxy and stress costs.
8. **Chronological validation:** train/discover on earlier periods, validate on later periods, preserve a final untouched holdout. Report event counts, instrument breadth, direction, median and tail outcomes, net expectancy, drawdown and dependence on a few extreme events.
9. **Live shadow mode:** only if historical evidence justifies it. Collect news live and timestamp actual receipt; generate signals to a log/Telegram sandbox only. No broker connection or order placement.

## Scalper decision gate

Do not start a candle-only “scalper” and call it a real scalper. It needs, at minimum, high-quality M1/tick history and robust spread/slippage assumptions. A true order-flow or order-book strategy additionally needs timestamped historical depth snapshots/deltas. Finam's documented current order book does not establish historical depth availability. OsEngine's depth strategies likewise cannot be fairly tested with the current candle-only snapshot.

## Stop conditions

Stop or downgrade the project if:
- news history has insufficient depth, incomplete source coverage or unreliable publication times;
- historical corrections cannot be reconstructed well enough to avoid look-ahead;
- intraday prices cannot be licensed/obtained at an acceptable cost;
- results disappear after conservative latency, spread and slippage;
- positive results come from one or two outlier events or a single instrument/regime.

## Explicit non-goals

- No live orders, broker execution, portfolio allocation or position sizing.
- No claim that news sentiment alone predicts price direction.
- No mixing news and scalper results into one strategy.
- No promotion based on gross returns or a single backtest.
- No hard-coded 44-stock universe; start with data-supported liquid names and expand only after coverage review.

## Current conclusion

The **news-data path is promising enough for a small read-only access and coverage test**, because Finam documents a dedicated stored-news history endpoint with source publication timestamps and linked symbols. The **historical intraday price path remains the blocker**: Finam's own M1 history is only seven days, and the longer-history vendor lead needs verification and licensing review. Thus the next sensible action is a low-cost sample validation, not building a trading strategy or scalper yet.


## Probe implementation

A manual GitHub Actions workflow and a read-only Python probe have been added:
- `.github/workflows/finam-news-intraday-probe.yml`
- `scripts/news_intraday_probe.py`
- `tests/test_news_intraday_probe.py`

The workflow reads only `FINAM_API_SECRET` from GitHub Actions secrets and calls authentication, news-source/history, and market-bars endpoints. It never calls account, order, position or execution endpoints. M1 requests are capped at the documented 7-day limit; M5 uses the requested 1–30 day interval. The output is uploaded as a 14-day artifact.

**Access prerequisite:** this workflow requires a repository Actions secret named `FINAM_API_SECRET`. The existing Finam AI Screener MCP connection in another project does not establish that this separate Trade API secret is already available here. Do not paste the secret into chat or commit it to the repository. No API request has been run from this environment because no Trade API credential was supplied to this task.
