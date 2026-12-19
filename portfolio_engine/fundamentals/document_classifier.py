"""Conservative classification of issuer disclosure titles.

Classification is metadata only: it never invents financial values or turns a
document into an eligible statement without a publication timestamp and
immutable source snapshot.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re


class DocumentKind(str, Enum):
    ANNUAL_REPORT = "annual_report"
    INTERIM_REPORT = "interim_report"
    FINANCIAL_STATEMENTS = "financial_statements"
    AUDIT_REPORT = "audit_report"
    MATERIAL_EVENT = "material_event"
    DIVIDEND = "dividend"
    CORPORATE_ACTION = "corporate_action"
    OTHER = "other"


class ReportingBasis(str, Enum):
    IFRS = "IFRS"
    RAS = "RAS"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ClassifiedDocument:
    kind: DocumentKind
    reporting_basis: ReportingBasis
    reporting_year: int | None
    reporting_quarter: int | None
    audited: bool
    requires_financial_extraction: bool
    matched_terms: tuple[str, ...]


def classify_disclosure(title: str, section: str = "") -> ClassifiedDocument:
    text = " ".join(f"{title} {section}".casefold().split())
    if not text.strip():
        raise ValueError("document title and section cannot both be empty")

    year_match = re.search(r"\b(20\d{2})\s*(?:г(?:од)?\.?)?\b", text)
    year = int(year_match.group(1)) if year_match else None
    quarter_match = re.search(r"\b([1-4])\s*(?:квартал|кв\.?)\b", text)
    quarter = int(quarter_match.group(1)) if quarter_match else None

    matched: list[str] = []
    if "мсфо" in text or "ifrs" in text:
        basis = ReportingBasis.IFRS
        matched.append("IFRS")
    elif "рсбу" in text or "бухгалтерск" in text or "российским стандартам бухгалтерского учета" in text:
        basis = ReportingBasis.RAS
        matched.append("RAS")
    else:
        basis = ReportingBasis.UNKNOWN

    audited = any(term in text for term in ("аудиторск", "заключение независимого аудитора", "audited"))
    if audited:
        matched.append("audit")

    if "годовой отчет" in text or "годовой отчёт" in text or "annual report" in text:
        kind = DocumentKind.ANNUAL_REPORT
        matched.append("annual_report")
    elif any(term in text for term in ("промежуточн", "полугод", "interim report", "за 1 квартал", "за 2 квартал", "за 3 квартал")):
        kind = DocumentKind.INTERIM_REPORT
        matched.append("interim_report")
    elif any(term in text for term in ("финансовая отчетность", "финансовая отчётность", "financial statements", "бухгалтерская отчетность", "бухгалтерская отчётность")):
        kind = DocumentKind.FINANCIAL_STATEMENTS
        matched.append("financial_statements")
    elif any(term in text for term in ("дивиденд", "рекомендации по распределению прибыли")):
        kind = DocumentKind.DIVIDEND
        matched.append("dividend")
    elif any(term in text for term in ("существенный факт", "существенного факта", "раскрытие инсайдерской информации", "material event")):
        kind = DocumentKind.MATERIAL_EVENT
        matched.append("material_event")
    elif any(term in text for term in ("реорганизац", "конвертац", "дроблен", "обратный выкуп", "corporate action")):
        kind = DocumentKind.CORPORATE_ACTION
        matched.append("corporate_action")
    elif audited:
        kind = DocumentKind.AUDIT_REPORT
        matched.append("audit_report")
    else:
        kind = DocumentKind.OTHER

    extract = kind in {
        DocumentKind.ANNUAL_REPORT,
        DocumentKind.INTERIM_REPORT,
        DocumentKind.FINANCIAL_STATEMENTS,
    }
    return ClassifiedDocument(
        kind=kind,
        reporting_basis=basis,
        reporting_year=year,
        reporting_quarter=quarter,
        audited=audited,
        requires_financial_extraction=extract,
        matched_terms=tuple(matched),
    )
