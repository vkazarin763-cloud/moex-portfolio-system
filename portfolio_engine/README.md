# MOEX Long/Short Portfolio Engine

This package is the isolated long-horizon fundamental portfolio system in the main MOEX repository.

It is separate from the existing public signal collector, intraday scanner, Telegram signal channel and their virtual-trade statistics.

**Target behavior:** autonomously analyze MOEX shares, select long/short holdings, manage the portfolio and execute real Finam orders without per-trade confirmation.

**Phase one:** shares only, minimum tradable lot, dynamic portfolio size and cash allocation, 12+ month investment horizon. No futures or options.

Read [the architecture and rollout specification](../docs/PORTFOLIO_ENGINE_AUTONOMOUS_EXECUTION.md) before implementation.

No live orders are enabled by this scaffold. Finam execution must use the current verified API contract, persistent idempotency, broker reconciliation and automatic fail-closed safeguards.

## Finam account connection (read-only verification phase)

The first broker integration step is deliberately read-only. `portfolio_engine.execution.finam_readonly.FinamReadOnlyClient` authenticates with the Finam Trade API, reads token details (including account IDs and the API's readonly flag), fetches a selected account snapshot (cash, positions, equity and unrealized P/L), and retrieves news history by publication-time interval with cursor pagination. It has no order-placement or cancellation methods.

Configure `FINAM_API_SECRET` as a GitHub Actions secret only after confirming that the token belongs to the dedicated experiment account. Never paste the secret into chat, source files, workflow output or logs. The adapter does not print it. Account IDs should be configured separately as protected deployment configuration, not guessed from a token. Do not run live workflows with an account ID until it has been matched against the Finam token's `account_ids` response.

Finam documents the session endpoints as `POST /v1/sessions` and `POST /v1/sessions/details`, and account reads as `GET /v1/accounts/{account_id}`. The adapter uses those documented REST endpoints. It deliberately does not infer order idempotency guarantees from the presence of a client order ID in the API schema. A future order adapter must verify the exact behavior against the current API and reconcile uncertain submissions before retrying.

Run the adapter tests with:

```bash
python -m unittest portfolio_engine.tests.test_finam_readonly -v
```

Official contract reference: [Finam Trade API gRPC/REST documentation](https://api.finam.ru/docs/grpc/), including [GetAccount](https://api.finam.ru/docs/grpc/getaccount.md) and [GetNewsHistory](https://api.finam.ru/docs/grpc/getnewshistory.md).

## MOEX ISS market-data adapter

`portfolio_engine.data.moex_iss.MoexISSClient` provides read-only share search and per-board quote retrieval from the public MOEX ISS JSON interface. It preserves the exchange's security identifiers, primary board, lot size, currency and listing level. Quote numbers are parsed as `Decimal`. Missing or malformed response blocks fail closed; this adapter does not invent fallback prices or instrument metadata.

This is market-reference data only. Before a symbol can enter a portfolio or an order intent, the engine must additionally verify current trading status, board eligibility, lot-size freshness, quote timestamp/spread, and the Finam instrument mapping. MOEX listing level is not used as a substitute for liquidity or short-sale permission.

Tests: `python -m unittest discover -s portfolio_engine/tests -v`.

## Point-in-time financial statements

`portfolio_engine.fundamentals.statements.FinancialStatement` is the normalized immutable statement record for IFRS/RAS data. It requires the reporting period, original publication time, retrieval time, currency/unit, Decimal metrics, source URL and content hash. A statement is not eligible for a historical decision until both publication and retrieval timestamps are at or before that decision. Revisions are stored as distinct source snapshots, never silently substituted into earlier dates.

The model and additive `ls_financial_statements` table are in place. A production crawler for issuer reports and disclosure documents is still pending; no source is currently represented as fully ingested merely because the data model exists.

## Issuer disclosures (read-only discovery phase)

`portfolio_engine.fundamentals.disclosure_ru.DisclosureRuClient` reads an issuer page on Disclosure.ru using its INN and extracts dated document rows, including the document title, source section, publication date, optional trigger date and original download URL. The parser supports both table layouts observed on the portal: tables with a separate trigger-date column and tables with only a publication-date column.

Publication dates on these issuer index pages are date-only, not precise intraday timestamps. The adapter therefore preserves `publication_precision="date"` and exposes a conservative end-of-day Moscow timestamp for point-in-time eligibility. It never substitutes the reporting-period/trigger date for the publication date. A missing issuer page or changed markup fails closed instead of returning an empty success.

The snapshot downloader stores the exact response bytes in memory with a SHA-256 digest and retrieval timestamp. It enforces a size limit and refuses redirects, preventing an issuer-page link from silently sending the downloader to an unrelated host. Persistent archival and PDF/XLS extraction are not implemented yet.

## MOEX instrument to legal-issuer identity

`portfolio_engine.fundamentals.issuer_mapping` introduces an explicit evidence-backed mapping record. A mapping binds an exact MOEX `SECID` (and optional ISIN / `emitent_id`) to a legal issuer's INN, legal name, source URL, source-content SHA-256 and timezone-aware review timestamp. INN checksums and evidence metadata are validated.

The mapping layer intentionally does **not** infer legal identity from ticker names, brand names, fuzzy text matches or an unverified `emitent_id`. The MOEX ISS securities fields currently collected by this project do not yet establish a verified INN link. A mapping must be populated from an official registry or issuer disclosure and reviewed before it can be used. Missing or duplicate SECID mappings raise an error instead of selecting an arbitrary issuer.

This is an identity-control primitive, not a populated issuer directory. No company should enter fundamental scoring until its mapping has been verified and its evidence snapshot retained.


## Disclosure document classification

`portfolio_engine.fundamentals.document_classifier.classify_disclosure` classifies disclosure titles conservatively into annual reports, interim reports, financial statements, audit reports, material events, dividends, corporate actions and other documents. It separately records IFRS/RAS/unknown basis, an explicitly stated reporting year/quarter, audit markers and the matched title terms.

Only annual/interim/financial-statement classes are marked for downstream financial extraction. This is a routing hint, not proof that the file contains parseable statements. Classification never creates metric values, publication timestamps or issuer identity. Unknown titles remain `other`; title-based RAS detection deliberately avoids broad substring matches.


## XLSX financial metric extraction

`portfolio_engine.fundamentals.xlsx_extractor.extract_xlsx_metrics` reads XLSX snapshots in read-only/data-only mode and extracts a deliberately narrow set of explicitly labelled metrics: revenue, net income, total assets, equity, total debt and operating cash flow. Each candidate retains its worksheet and exact numeric cell, the matched source label, an explicitly visible period header when found, and unit/currency hints.

Values are returned as Decimal and are never scaled based on a unit hint. The extractor does not infer a missing reporting period, currency or unit, does not fill missing values, and does not calculate financial ratios. Unknown labels are ignored. It enforces file, sheet, row and column limits. The output is a set of reviewable metric candidates, not yet an approved FinancialStatement and not yet eligible for scoring. PDF/OCR extraction and issuer-specific statement layouts remain separate follow-up work.


## Downside continuation research screener

`portfolio_engine.downside_screen.assess_downside` ranks MOEX share candidates where a 20-session drawdown, negative 5/20-session momentum, relative underperformance and volume confirmation are corroborated by a negative fundamental or news catalyst. It rejects stale quotes, wide spreads and positive counter-catalysts. Thresholds are explicit and configurable; the result includes a score, reasons and exclusions.

This is a **research shortlist only**. It does not establish that a share is borrowable/shortable at Finam, does not calculate an executable entry/stop/target, does not create a portfolio target and cannot place orders. The caller must supply verified market observations and timestamped fundamental/news evidence. Until live data adapters, short-sale permission/borrow checks, historical validation and execution controls are independently verified, keep it out of live execution.


## Market quotes and Finam news ingestion (read-only)

The MOEX ISS adapter requests the standard `columns/data` JSON representation. The extended JSON mode is deliberately not used because it returns a different list-of-objects shape. Share quotes retain the exchange `SYSTIME` as a timezone-aware UTC observation timestamp (interpreting the exchange's naive clock as Europe/Moscow) and expose a bid/offer spread percentage. The public quote endpoint and response fields were checked against a live SBER/TQBR response on 2026-12-18. This is a one-time contract check, not a production availability guarantee. The current share-search endpoint does not populate every optional instrument field such as lot size/listing level; those must be sourced from a verified instrument reference before sizing or trading.

The Finam read-only client now has `get_all_news_history`, which follows the documented `next_cursor` pagination, normalizes `id/version/source/title/text/published_at/received_at/url/language/symbols/deleted`, keeps the newest version per source/news ID, and fails closed on repeated cursors or an exhausted page budget. Deleted/withdrawn events are retained as tombstones with empty title/body so downstream research can invalidate earlier derived assessments. Publication timestamps remain UTC and are never replaced with retrieval time. Official schema: [Finam GetNewsHistory](https://api.finam.ru/docs/grpc/getnewshistory.md).

## Hypothetical short-trade journal

`portfolio_engine.virtual_short_ledger` records research-only hypothetical equity shorts, with share quantity derived from lots and the configured lot size. It calculates gross P/L, opening/closing commissions and net P/L, and supports open-trade mark-to-market. The default commission model uses the previously supplied experiment assumptions: 0.28% on the opening sell and 0% on the covering buy. These are configurable and must be reconciled with the actual tariff before interpreting results.

This ledger is not evidence that a short sale was borrowable or executable. It currently excludes borrow/financing charges, dividends owed to the lender, taxes, market impact and slippage. Reports must label results as **hypothetical, before omitted short costs**. It is not connected to Finam order placement. The additive SQL tables for news snapshots, quote snapshots and virtual shorts are in `storage/schema.sql`; no migration has been applied to Supabase.


## Timestamp-safe downside research cycle

`portfolio_engine.research_cycle.evaluate_and_record_virtual_short` joins one MOEX share snapshot with normalized Finam news and point-in-time financial evidence. It recalculates quote age from the actual observation timestamp, rejects future quotes, requires both publication and retrieval timestamps for news, ignores withdrawn news tombstones, and only treats financial evidence as valid when both source timestamps precede the decision. It then invokes the downside screener and, only for eligible research candidates, creates a one-minimum-lot hypothetical short in the separate paper ledger.

The thesis key is a stable SHA-256 digest of the share and its supporting evidence versions. The runner accepts persisted thesis IDs and refuses to create a duplicate. The caller must enforce a database UNIQUE constraint on that key and persist the trade and key atomically; the in-memory check alone is not cross-run persistence. The current function is a deterministic research-cycle component, not a scheduled ingestion worker: fetching, historical return calculation, instrument reference verification, persistence and daily mark-to-market still need their own adapters.

No Finam order API is called. No real short-sale availability is inferred. Keep live execution disabled.


## Persistent virtual-trade journal and daily valuation

`portfolio_engine.storage.supabase_short_trade_store.SupabaseShortTradeStore`
provides server-side PostgREST operations for the research journal:
- atomic insert-if-new for virtual trades using the unique thesis/cycle key;
- retrieval of currently open hypothetical shorts;
- append-only mark snapshots unique by trade and exchange observation timestamp.

`portfolio_engine.mark_to_market.mark_open_virtual_shorts` accepts fresh MOEX
quote objects and marks every persisted open paper short. It rejects missing,
stale and future-dated quotes, calculates short gross P/L, subtracts opening
commission and estimates the closing commission, then stores a unique valuation
snapshot. A repeated quote timestamp is reported as a duplicate and is not
counted twice. This is a callable daily valuation component, not yet a scheduled
production job. It never submits broker orders or closes trades automatically.

The additive SQL now includes `ls_virtual_short_marks`, with RLS enabled and
Data API access restricted to the server role. The schema remains unapplied:
the correct Supabase project must first be identified, backed up and explicitly
migrated. Keep the service-role secret in a trusted server runtime only.


## Independent fundamental research and execution gate

The configured research runner now uses `run_fundamental_research_cycle`: it discovers the bounded listing-level 1-3 share universe, retrieves a bounded seven-day Finam news window, and assesses only verified point-in-time `FinancialStatement` records. If Finam pagination reaches its safety cap, normalized partial news is retained but `news_history_complete=false` and a warning is included in the run summary; financial research continues without pretending the news scan was complete. It does not request current quotes, daily candles, benchmark history or an open trading session. Missing statements and missing metric coverage are reported as `insufficient_fundamental_data`; no zero-filled metrics or synthetic company scores are produced.

`portfolio_engine.fundamentals.research.assess_fundamentals` is the quote-independent evidence-coverage stage. `execution_gate` is a separate fail-closed check for the latest quote, timestamp freshness, primary board, spread, lot size and market session. The research runner intentionally reports execution as not evaluated; a separate just-in-time execution decision must invoke the gate immediately before any proposed order.

The ingestion path is now implemented and callable when a reviewed `InstrumentIssuerMapping` registry is supplied: it fetches issuer document indexes from disclosure.ru, classifies annual IFRS/RAS reports, downloads official XLSX snapshots, and promotes values only when all six required metrics are uniquely identified for the same reporting year and have consistent explicit currency/unit hints. PDF files, unknown reporting basis, incomplete tables, ambiguous values, future publications and missing mappings are not promoted. The configured workflow still has no populated reviewed issuer registry, so its live batch will report insufficient data until mappings are added from official evidence. `quality_scoring.score_fundamental_quality` ranks only companies with two adjacent complete annual statements using disclosed revenue growth, net margin, debt/equity and operating-cash conversion. This is a transparent business-quality score, not a fair-value estimate, target price or probability of profit; valuation and industry-relative analysis remain separate future stages. No real orders or Supabase writes are introduced.
