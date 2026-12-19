"""Strict point-in-time ingestion of annual XLSX disclosures.

Only explicitly verified SECID-to-issuer mappings are accepted. A disclosure
becomes a FinancialStatement only when its title identifies a reporting basis
and year, the original publication date is known, and every required metric has
one unambiguous value with consistent unit/currency hints. Ambiguous or PDF
documents remain evidence candidates, never fabricated statements.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable
from zoneinfo import ZoneInfo

from portfolio_engine.fundamentals.disclosure_ru import DisclosureRuClient
from portfolio_engine.fundamentals.document_classifier import (
    DocumentKind, ReportingBasis, classify_disclosure,
)
from portfolio_engine.fundamentals.issuer_mapping import InstrumentIssuerMapping
from portfolio_engine.fundamentals.statements import FinancialStatement
from portfolio_engine.fundamentals.xlsx_extractor import ALIASES, MetricCandidate, extract_xlsx_metrics

MOSCOW = ZoneInfo("Europe/Moscow")
REQUIRED_METRICS = frozenset(ALIASES)


def _annual_period(year: int):
    start = datetime(year, 1, 1, tzinfo=timezone.utc)
    end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    return start, end


def _select_annual_metrics(
    candidates: Iterable[MetricCandidate], year: int,
) -> tuple[dict, str, str] | None:
    selected: dict[str, tuple[object, str | None, str | None]] = {}
    for metric in REQUIRED_METRICS:
        matches = [
            item for item in candidates
            if item.metric == metric and item.period_label == str(year)
        ]
        if metric == "total_debt" and len(matches) == 2:
            labels = {
                " ".join(item.label.casefold().replace("ё", "е").split())
                for item in matches
            }
            expected = {
                "долгосрочные заемные средства",
                "краткосрочные заемные средства",
            }
            if labels != expected:
                return None
            if len({item.unit_hint for item in matches}) != 1 or len({item.currency_hint for item in matches}) != 1:
                return None
            selected[metric] = (
                sum((item.value for item in matches)),
                matches[0].unit_hint,
                matches[0].currency_hint,
            )
            continue
        if len(matches) != 1:
            return None
        selected[metric] = (matches[0].value, matches[0].unit_hint, matches[0].currency_hint)
    units = {item[1] for item in selected.values()}
    currencies = {item[2] for item in selected.values()}
    if len(units) != 1 or None in units or len(currencies) != 1 or None in currencies:
        return None
    return ({key: item[0] for key, item in selected.items()},
            next(iter(currencies)), next(iter(units)))


def ingest_disclosure_statements(
    mappings: Iterable[InstrumentIssuerMapping],
    client: DisclosureRuClient,
    *,
    decision_at: datetime,
    max_documents_per_issuer: int = 20,
) -> tuple[FinancialStatement, ...]:
    """Fetch and normalize verified annual XLSX statements; fail closed on ambiguity."""
    if decision_at.tzinfo is None or decision_at.utcoffset() is None:
        raise ValueError("decision_at must be timezone-aware")
    if not 1 <= max_documents_per_issuer <= 100:
        raise ValueError("max_documents_per_issuer must be between 1 and 100")
    statements: list[FinancialStatement] = []
    seen: set[tuple[str, str, str]] = set()
    for mapping in mappings:
        documents = client.list_documents(mapping.issuer.inn)
        eligible_documents = []
        for document in documents:
            classified = classify_disclosure(document.title, document.section)
            if (classified.kind == DocumentKind.ANNUAL_REPORT
                    and classified.reporting_basis in {ReportingBasis.IFRS, ReportingBasis.RAS}
                    and classified.reporting_year is not None):
                eligible_documents.append((document, classified))
        for document, classified in eligible_documents[:max_documents_per_issuer]:
            published_at = document.conservative_published_at
            if published_at > decision_at:
                continue
            dedupe_key = (mapping.secid, document.document_url, document.published_on.isoformat())
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            snapshot = client.download_snapshot(document.document_url)
            if snapshot.retrieved_at > decision_at or not snapshot.content.startswith(b"PK"):
                continue
            try:
                candidates = extract_xlsx_metrics(snapshot.content)
            except ValueError:
                continue
            selected = _select_annual_metrics(candidates, classified.reporting_year)
            if selected is None:
                continue
            metrics, currency, unit = selected
            period_start, period_end = _annual_period(classified.reporting_year)
            statements.append(FinancialStatement(
                issuer_id=mapping.issuer.inn,
                instrument=mapping.secid,
                statement_type=classified.reporting_basis.value,
                period_start=period_start,
                period_end=period_end,
                published_at=published_at,
                retrieved_at=snapshot.retrieved_at,
                currency=currency,
                unit=unit,
                metrics=metrics,
                source_url=snapshot.source_url,
                source_hash=snapshot.content_sha256,
            ))
    return tuple(statements)
