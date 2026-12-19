"""Read-only ingestion of annual Russian accounting reports from FNS BFO PDFs.

The FNS export date is checked against retrieval date. Since the PDF exposes
only date precision, published_at records the exact first-observed retrieval
timestamp, not an inferred midnight or the issuer's original filing timestamp.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
import re

import requests
from pypdf import PdfReader

from portfolio_engine.fundamentals.issuer_mapping import InstrumentIssuerMapping
from portfolio_engine.fundamentals.statements import FinancialStatement

MOSCOW = ZoneInfo("Europe/Moscow")
MAX_PDF_BYTES = 30 * 1024 * 1024



@dataclass(frozen=True)
class FNSBFOReportSnapshot:
    source_url: str
    retrieval_url: str
    content_type: str
    retrieved_at: datetime
    content_sha256: str
    content: bytes


class FNSBFOClient:
    """Download only official FNS BFO report exports over verified HTTPS."""

    def __init__(
        self,
        session: requests.Session | None = None,
        *,
        timeout: tuple[float, float] = (15.0, 45.0),
        max_bytes: int = MAX_PDF_BYTES,
    ) -> None:
        self.session = session or requests.Session()
        self.timeout = timeout
        self.max_bytes = max_bytes
        if not 1 <= max_bytes <= MAX_PDF_BYTES:
            raise ValueError("FNS BFO PDF size limit must be between 1 byte and 30 MiB")
        self.session.headers.setdefault("User-Agent", "MOEX-Portfolio-Research/0.1 (read-only)")

    def download_report(self, url: str) -> FNSBFOReportSnapshot:
        parsed = urlparse(url)
        if (parsed.scheme != "https" or parsed.hostname != "bo.nalog.gov.ru"
                or not re.fullmatch(r"/download/bfo/pdf/\d+", parsed.path)):
            raise ValueError("FNS BFO URL must be an official report PDF download")
        response = self.session.get(url, timeout=self.timeout, stream=True, allow_redirects=False)
        if response.status_code == 403:
            response.close()
            return self._download_via_reader(url)
        try:
            if 300 <= response.status_code < 400:
                raise ValueError("FNS BFO redirects are not followed")
            response.raise_for_status()
            final = urlparse(getattr(response, "url", url))
            if final.scheme != "https" or final.hostname != "bo.nalog.gov.ru":
                raise ValueError("FNS BFO report resolved outside the official host")
            declared = response.headers.get("Content-Length")
            if declared:
                try:
                    if int(declared) > self.max_bytes:
                        raise ValueError("FNS BFO PDF exceeds configured size limit")
                except ValueError as exc:
                    if "exceeds" in str(exc):
                        raise
                    raise ValueError("FNS BFO PDF has invalid Content-Length") from exc
            chunks: list[bytes] = []
            size = 0
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue
                size += len(chunk)
                if size > self.max_bytes:
                    raise ValueError("FNS BFO PDF exceeds configured size limit")
                chunks.append(chunk)
            content = b"".join(chunks)
            if not content.startswith(b"%PDF"):
                raise ValueError("FNS BFO response is not a PDF")
            return FNSBFOReportSnapshot(
                source_url=url, retrieval_url=url, content_type="application/pdf",
                retrieved_at=datetime.now(timezone.utc),
                content_sha256=sha256(content).hexdigest(), content=content,
            )
        finally:
            response.close()

    def _download_via_reader(self, source_url: str) -> FNSBFOReportSnapshot:
        """Fallback to Jina Reader for FNS's 403-protected public PDF endpoint."""
        reader_url = "https://r.jina.ai/" + source_url
        response = self.session.get(
            reader_url, timeout=self.timeout,
            headers={"Accept": "application/json"},
        )
        try:
            response.raise_for_status()
            text = ""
            try:
                payload = response.json()
                if isinstance(payload, dict):
                    data = payload.get("data", payload)
                    if isinstance(data, dict):
                        text = data.get("content") or payload.get("content") or ""
            except (ValueError, TypeError):
                text = ""
            if not text:
                text = getattr(response, "text", "") or ""
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Jina Reader returned no FNS BFO report text")
            if len(text.encode("utf-8")) > self.max_bytes:
                raise ValueError("FNS BFO extracted text exceeds configured size limit")
            if "Бухгалтерский баланс" not in text or "Отчет о движении денежных средств" not in text:
                raise ValueError("Jina Reader response is not a complete FNS BFO annual report")
            content = text.encode("utf-8")
            return FNSBFOReportSnapshot(
                source_url=source_url, retrieval_url=reader_url,
                content_type="text/markdown",
                retrieved_at=datetime.now(timezone.utc),
                content_sha256=sha256(content).hexdigest(), content=content,
            )
        finally:
            response.close()



def _normalize(value: str) -> str:
    return re.sub(r"[^0-9a-zа-я]+", "", value.casefold().replace("ё", "е"))


def _decimal(value: str) -> Decimal | None:
    raw = value.strip().replace("\u00a0", "").replace(" ", "").replace(",", ".")
    if raw in {"", "-", "—", "–"}:
        return None
    negative = raw.startswith("(") and raw.endswith(")")
    if negative:
        raw = raw[1:-1]
    try:
        result = Decimal(raw)
    except InvalidOperation:
        return None
    if not result.is_finite():
        return None
    return -result if negative else result


def _row_values(section: str, code: str, *, minimum: int = 2) -> tuple[Decimal, ...]:
    """Read distinct numeric cells from one PDF table row; fail closed if columns collapse."""
    for line in section.splitlines():
        match = re.search(rf"(?<!\d){re.escape(code)}(?!\d)", line)
        if not match:
            continue
        tail = line[match.end():].strip()
        if "|" in tail:
            cells = tail.split("|")
        else:
            cells = re.split(r"\t+| {2,}", tail)
        values = []
        for cell in cells:
            parsed = _decimal(cell)
            if parsed is not None:
                values.append(parsed)
        if len(values) >= minimum:
            return tuple(values)
    raise ValueError(f"FNS BFO line {code} is missing or PDF columns are ambiguous")


def _section(text: str, start: str, end: str) -> str:
    start_at = text.casefold().find(start.casefold())
    if start_at < 0:
        raise ValueError(f"FNS BFO section is missing: {start}")
    body = text[start_at + len(start):]
    end_at = body.casefold().find(end.casefold())
    return body if end_at < 0 else body[:end_at]


def _extract_report_text(content: bytes) -> str:
    if not content or len(content) > MAX_PDF_BYTES or not content.startswith(b"%PDF"):
        raise ValueError("FNS BFO content must be a non-empty PDF under 30 MiB")
    try:
        reader = PdfReader(BytesIO(content), strict=True)
        if len(reader.pages) > 200:
            raise ValueError("FNS BFO PDF has too many pages")
        pages = [page.extract_text(extraction_mode="layout") or page.extract_text() or ""
                 for page in reader.pages]
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("FNS BFO PDF could not be parsed") from exc
    text = "\n".join(pages)
    if not text.strip():
        raise ValueError("FNS BFO PDF contains no extractable text")
    return text


def parse_fns_bfo_text(
    text: str,
    mapping: InstrumentIssuerMapping,
    *,
    source_url: str,
    source_hash: str,
    retrieved_at: datetime,
    decision_at: datetime,
    retrieval_url: str | None = None,
) -> tuple[FinancialStatement, ...]:
    """Normalize annual RAS statements from extracted official FNS BFO text."""
    if decision_at.tzinfo is None or decision_at.utcoffset() is None:
        raise ValueError("decision_at must be timezone-aware")
    if retrieved_at.tzinfo is None or retrieved_at.utcoffset() is None:
        raise ValueError("retrieved_at must be timezone-aware")
    if not re.fullmatch(r"[0-9a-f]{64}", source_hash):
        raise ValueError("source_hash must be a SHA-256 digest")
    if not re.search(rf"(?<!\d){re.escape(mapping.issuer.inn)}(?!\d)", text):
        raise ValueError("FNS BFO PDF INN does not match verified issuer mapping")
    if _normalize(mapping.issuer.legal_name) not in _normalize(text):
        raise ValueError("FNS BFO PDF legal name does not match verified issuer mapping")
    generated = re.search(r"Дата формирования информации[\s|:]*([0-3]\d\.[01]\d\.\d{4})", text, re.IGNORECASE)
    if not generated:
        raise ValueError("FNS BFO PDF has no verifiable registry export date")
    generated_date = datetime.strptime(generated.group(1), "%d.%m.%Y").date()
    if generated_date > retrieved_at.astimezone(MOSCOW).date():
        raise ValueError("FNS BFO report export date is later than retrieval date")
    # The PDF gives a date, not a time. Use the exact first-observed retrieval
    # timestamp as the point-in-time availability boundary, never midnight.
    observed_at = retrieved_at

    balance = _section(text, "Бухгалтерский баланс", "Отчет о финансовых результатах")
    income = _section(text, "Отчет о финансовых результатах", "Отчет об изменениях капитала")
    cashflow = _section(text, "Отчет о движении денежных средств", "Аудиторское заключение")
    year_match = re.search(r"На 31 декабря\s+((?:19|20)\d{2})\s*г", balance)
    if not year_match:
        year_match = re.search(r"За\s+((?:19|20)\d{2})\s*г", income)
    if not year_match:
        raise ValueError("FNS BFO annual reporting year could not be identified")
    latest_year = int(year_match.group(1))
    if not 2000 <= latest_year <= decision_at.year:
        raise ValueError("FNS BFO reporting year is outside the supported range")

    values = {
        "total_assets": _row_values(balance, "1600"),
        "equity": _row_values(balance, "1300"),
        "long_term_debt": _row_values(balance, "1410"),
        "short_term_debt": _row_values(balance, "1510"),
        "revenue": _row_values(income, "2110"),
        "net_income": _row_values(income, "2400"),
        "operating_cash_flow": _row_values(cashflow, "4100"),
    }
    output: list[FinancialStatement] = []
    for offset, year in enumerate((latest_year, latest_year - 1)):
        try:
            metrics = {
                "total_assets": values["total_assets"][offset],
                "equity": values["equity"][offset],
                "total_debt": values["long_term_debt"][offset] + values["short_term_debt"][offset],
                "revenue": values["revenue"][offset],
                "net_income": values["net_income"][offset],
                "operating_cash_flow": values["operating_cash_flow"][offset],
            }
        except IndexError as exc:
            raise ValueError(f"FNS BFO report lacks comparative values for {year}") from exc
        period_start = datetime(year, 1, 1, tzinfo=timezone.utc)
        period_end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
        output.append(FinancialStatement(
            issuer_id=mapping.issuer.inn,
            instrument=mapping.secid,
            statement_type="RAS",
            period_start=period_start,
            period_end=period_end,
            published_at=observed_at,
            retrieved_at=retrieved_at,
            currency="RUB",
            unit="thousand_RUB",
            metrics=metrics,
            source_url=source_url,
            source_hash=source_hash,
            retrieval_url=retrieval_url,
        ))
    return tuple(output)


def parse_fns_bfo_statements(
    content: bytes,
    mapping: InstrumentIssuerMapping,
    *,
    source_url: str,
    retrieved_at: datetime,
    decision_at: datetime,
    retrieval_url: str | None = None,
) -> tuple[FinancialStatement, ...]:
    if content.startswith(b"%PDF"):
        text = _extract_report_text(content)
    else:
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("FNS BFO extracted text is not UTF-8") from exc
        if not text.strip():
            raise ValueError("FNS BFO extracted text is empty")
    return parse_fns_bfo_text(
        text, mapping, source_url=source_url,
        source_hash=sha256(content).hexdigest(),
        retrieved_at=retrieved_at, decision_at=decision_at,
        retrieval_url=retrieval_url,
    )


def ingest_fns_bfo_statements(
    mappings: tuple[InstrumentIssuerMapping, ...] | list[InstrumentIssuerMapping],
    client: FNSBFOClient,
    *,
    decision_at: datetime,
) -> tuple[FinancialStatement, ...]:
    statements: list[FinancialStatement] = []
    for mapping in mappings:
        if not mapping.financial_report_url:
            continue
        snapshot = client.download_report(mapping.financial_report_url)
        statements.extend(parse_fns_bfo_statements(
            snapshot.content, mapping, source_url=snapshot.source_url,
            retrieved_at=snapshot.retrieved_at, decision_at=decision_at,
            retrieval_url=snapshot.retrieval_url,
        ))
    return tuple(statements)
