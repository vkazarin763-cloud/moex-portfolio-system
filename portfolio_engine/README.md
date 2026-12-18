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

Example:

```python
from portfolio_engine.fundamentals.disclosure_ru import DisclosureRuClient

documents = DisclosureRuClient().list_documents("<issuer INN>")
for document in documents:
    print(document.title, document.published_on, document.document_url)
```

This is currently a document-index adapter only. It does not yet download/archive the linked files, extract PDF/XLS metrics, or map issuer INNs to MOEX tickers. Those are separate steps requiring validated issuer identity mapping and immutable source snapshots. The portal's index page is the authority for the publication date; the report's accounting period is retained separately as its trigger/reporting context.
