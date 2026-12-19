"""Read-only annual accounting report ingestion from Interfax e-disclosure.

The issuer page supplies the annual-report period and exact publication date;
the attached ZIP contains the original forms. Only XLSX evidence is promoted.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timezone
from hashlib import sha256
from html.parser import HTMLParser
from io import BytesIO
from urllib.parse import urljoin, urlparse, parse_qs
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo
import re

import requests

from portfolio_engine.fundamentals.disclosure_ingestion import _select_annual_metrics
from portfolio_engine.fundamentals.issuer_mapping import InstrumentIssuerMapping
from portfolio_engine.fundamentals.statements import FinancialStatement
from portfolio_engine.fundamentals.xlsx_extractor import extract_xlsx_metrics

BASE_URL = "https://www.e-disclosure.ru/"
OFFICIAL_HOSTS = {"www.e-disclosure.ru", "e-disclosure.ru"}
MOSCOW = ZoneInfo("Europe/Moscow")
MAX_ARCHIVE_BYTES = 40 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 120 * 1024 * 1024
MAX_XLSX_FILES = 80


@dataclass(frozen=True)
class InterfaxAnnualDocument:
    company_id: int
    company_title: str
    reporting_year: int
    reporting_basis: str
    document_type: str
    published_on: datetime
    source_page_url: str
    document_url: str

    @property
    def published_at(self) -> datetime:
        return datetime.combine(self.published_on.date(), time(23, 59, 59), MOSCOW)


@dataclass(frozen=True)
class InterfaxArchiveSnapshot:
    source_url: str
    retrieval_url: str
    retrieved_at: datetime
    content_sha256: str
    content: bytes


class _IndexParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[tuple[str, tuple[str, ...]]]] = []
        self._row: list[tuple[str, tuple[str, ...]]] | None = None
        self._cell_text: list[str] | None = None
        self._cell_links: list[str] | None = None
        self.all_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = dict(attrs)
        if tag == "tr":
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            self._cell_text = []
            self._cell_links = []
        elif tag == "a" and self._cell_links is not None:
            href = attrs_dict.get("href")
            if href:
                self._cell_links.append(href)

    def handle_data(self, data: str) -> None:
        self.all_text.append(data)
        if self._cell_text is not None:
            self._cell_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self._cell_text is not None and self._row is not None:
            value = " ".join("".join(self._cell_text).split())
            self._row.append((value, tuple(self._cell_links or ())))
            self._cell_text = None
            self._cell_links = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None


def _norm(value: str) -> str:
    return re.sub(r"[^0-9a-zа-я]+", "", value.casefold().replace("ё", "е"))


def _header_index(headers: list[str], phrase: str) -> int:
    target = _norm(phrase)
    for index, value in enumerate(headers):
        if target in _norm(value):
            return index
    raise ValueError(f"Interfax annual report index has no '{phrase}' column")


def parse_interfax_annual_index(
    html: str,
    page_url: str,
    *,
    company_id: int,
    expected_company_title: str,
    reporting_basis: str = "RAS",
) -> tuple[InterfaxAnnualDocument, ...]:
    if reporting_basis not in {"RAS", "IFRS"}:
        raise ValueError("reporting_basis must be RAS or IFRS")
    expected_type = "3" if reporting_basis == "RAS" else "4"
    page = urlparse(page_url)
    query = parse_qs(page.query)
    if (page.scheme != "https" or page.hostname not in OFFICIAL_HOSTS
            or page.path.casefold() != "/portal/files.aspx"
            or query.get("id") != [str(company_id)]
            or query.get("type") != [expected_type]):
        raise ValueError("Interfax issuer index URL does not match the reviewed company ID and report type")
    if not expected_company_title.strip():
        raise ValueError("expected Interfax company title is required")
    parser = _IndexParser()
    parser.feed(html)
    page_text = " ".join(parser.all_text)
    if _norm(expected_company_title) not in _norm(page_text):
        excerpt = " ".join(page_text.split())[:220]
        raise ValueError(
            "Interfax company page title does not match the reviewed issuer mapping; "
            f"page excerpt={excerpt!r}"
        )
    header_pos = next(
        (i for i, row in enumerate(parser.rows)
         if any(_norm("Тип документа") in _norm(cell[0]) for cell in row)),
        None,
    )
    if header_pos is None:
        raise ValueError("Interfax annual report table header was not found")
    headers = [cell[0] for cell in parser.rows[header_pos]]
    type_idx = _header_index(headers, "Тип документа")
    period_idx = _header_index(headers, "Отчетный период")
    posted_idx = _header_index(headers, "Дата размещения")
    file_idx = _header_index(headers, "Файл")

    documents: list[InterfaxAnnualDocument] = []
    for row in parser.rows[header_pos + 1:]:
        if max(type_idx, period_idx, posted_idx, file_idx) >= len(row):
            continue
        document_type = row[type_idx][0]
        period = row[period_idx][0].strip()
        year_match = re.fullmatch(r"((?:19|20)\d{2})", period)
        if not year_match or "годовая" not in document_type.casefold():
            continue
        is_ifrs = "консолидированная" in document_type.casefold()
        is_ras = "бухгалтерская отчетность" in document_type.casefold()
        if reporting_basis == "IFRS" and not is_ifrs:
            continue
        if reporting_basis == "RAS" and (not is_ras or is_ifrs):
            continue
        date_match = re.search(r"([0-3]\d\.[01]\d\.\d{4})", row[posted_idx][0])
        if not date_match:
            continue
        try:
            posted_on = datetime.strptime(date_match.group(1), "%d.%m.%Y")
        except ValueError:
            continue
        links = row[file_idx][1]
        href = next((item for item in links if "FileLoad.ashx" in item), None)
        if not href:
            continue
        document_url = urljoin(page_url, href)
        parsed = urlparse(document_url)
        file_id = parse_qs(parsed.query).get("Fileid", [""])[0]
        if (parsed.scheme != "https" or parsed.hostname not in OFFICIAL_HOSTS
                or parsed.path.casefold() != "/portal/fileload.ashx"
                or not file_id.isdigit()):
            continue
        documents.append(InterfaxAnnualDocument(
            company_id=company_id,
            company_title=expected_company_title,
            reporting_year=int(year_match.group(1)),
            reporting_basis=reporting_basis,
            document_type=document_type,
            published_on=posted_on,
            source_page_url=page_url,
            document_url=document_url,
        ))
    if not documents:
        raise ValueError(f"no annual {reporting_basis} reports found in Interfax issuer index")
    # Prefer the most recently posted original/revised report for each year.
    latest_by_year: dict[int, InterfaxAnnualDocument] = {}
    for document in documents:
        current = latest_by_year.get(document.reporting_year)
        if current is None or document.published_on > current.published_on:
            latest_by_year[document.reporting_year] = document
    return tuple(sorted(latest_by_year.values(), key=lambda item: item.reporting_year, reverse=True))


class InterfaxDisclosureClient:
    """Fetch annual report indexes and ZIP archives from official Interfax pages."""

    def __init__(
        self,
        session: requests.Session | None = None,
        *,
        timeout: tuple[float, float] = (15.0, 45.0),
        max_archive_bytes: int = MAX_ARCHIVE_BYTES,
    ) -> None:
        self.session = session or requests.Session()
        self.timeout = timeout
        self.max_archive_bytes = max_archive_bytes
        if not 1 <= max_archive_bytes <= MAX_ARCHIVE_BYTES:
            raise ValueError("Interfax archive size limit must be between 1 byte and 40 MiB")
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        })

    @staticmethod
    def company_url(company_id: int, reporting_basis: str = "RAS") -> str:
        if company_id <= 0:
            raise ValueError("Interfax company ID must be positive")
        if reporting_basis not in {"RAS", "IFRS"}:
            raise ValueError("reporting_basis must be RAS or IFRS")
        report_type = 3 if reporting_basis == "RAS" else 4
        return urljoin(BASE_URL, f"portal/files.aspx?id={company_id}&type={report_type}")

    def list_annual_documents(
        self,
        company_id: int,
        expected_company_title: str,
        *,
        reporting_basis: str = "RAS",
    ) -> tuple[InterfaxAnnualDocument, ...]:
        url = self.company_url(company_id, reporting_basis)
        response = self.session.get(
            url, timeout=self.timeout,
            headers={"Referer": BASE_URL},
        )
        response.raise_for_status()
        response.encoding = response.apparent_encoding or response.encoding
        try:
            return parse_interfax_annual_index(
                response.text, url, company_id=company_id,
                expected_company_title=expected_company_title,
                reporting_basis=reporting_basis,
            )
        except ValueError as initial_error:
            # Interfax currently renders the issuer table client-side. A raw
            # requests response can be only the loading shell; render it in a
            # real browser before deciding that the issuer mapping is invalid.
            rendered_html = self._render_issuer_page(url)
            try:
                return parse_interfax_annual_index(
                    rendered_html, url, company_id=company_id,
                    expected_company_title=expected_company_title,
                    reporting_basis=reporting_basis,
                )
            except ValueError as rendered_error:
                raise ValueError(
                    f"Interfax raw and browser-rendered pages failed: {rendered_error}"
                ) from initial_error

    def _render_issuer_page(self, url: str) -> str:
        """Render the public issuer index when the server returns a JS shell."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is required to render the Interfax issuer page"
            ) from exc
        user_agent = self.session.headers.get("User-Agent", "")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
            )
            try:
                page = browser.new_page(
                    locale="ru-RU",
                    user_agent=user_agent or None,
                    viewport={"width": 1440, "height": 1000},
                )
                page.set_extra_http_headers({
                    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8",
                    "Referer": BASE_URL,
                })
                page.goto(url, wait_until="domcontentloaded", timeout=60_000)
                page.wait_for_selector("table", timeout=30_000)
                try:
                    page.wait_for_load_state("networkidle", timeout=8_000)
                except Exception:
                    pass
                for cookie in page.context.cookies():
                    self.session.cookies.set(
                        cookie["name"], cookie["value"],
                        domain=cookie.get("domain"), path=cookie.get("path", "/"),
                    )
                return page.content()
            finally:
                browser.close()

    def download_archive(self, document: InterfaxAnnualDocument) -> InterfaxArchiveSnapshot:
        parsed = urlparse(document.document_url)
        file_id = parse_qs(parsed.query).get("Fileid", [""])[0]
        if (parsed.scheme != "https" or parsed.hostname not in OFFICIAL_HOSTS
                or parsed.path.casefold() != "/portal/fileload.ashx"
                or not file_id.isdigit()):
            raise ValueError("Interfax archive URL is not an official FileLoad link")
        response = self.session.get(
            document.document_url,
            headers={
                "Referer": document.source_page_url,
                "Accept": "application/zip, application/octet-stream, */*",
            },
            timeout=self.timeout,
            stream=True,
            allow_redirects=True,
        )
        try:
            response.raise_for_status()
            final = urlparse(getattr(response, "url", document.document_url))
            if (final.scheme != "https" or not final.hostname
                    or not (final.hostname in OFFICIAL_HOSTS or final.hostname.endswith(".e-disclosure.ru"))):
                raise ValueError("Interfax archive resolved outside the official disclosure domain")
            chunks: list[bytes] = []
            size = 0
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue
                size += len(chunk)
                if size > self.max_archive_bytes:
                    raise ValueError("Interfax annual report archive exceeds configured size limit")
                chunks.append(chunk)
            content = b"".join(chunks)
            if not content.startswith(b"PK"):
                raise ValueError("Interfax annual report response is not a ZIP archive")
            return InterfaxArchiveSnapshot(
                source_url=document.document_url,
                retrieval_url=getattr(response, "url", document.document_url),
                retrieved_at=datetime.now(timezone.utc),
                content_sha256=sha256(content).hexdigest(),
                content=content,
            )
        finally:
            response.close()


def _archive_candidates(content: bytes) -> tuple:
    try:
        archive = ZipFile(BytesIO(content))
    except BadZipFile as exc:
        raise ValueError("Interfax annual report is not a valid ZIP archive") from exc
    candidates = []
    xlsx_names = [
        name for name in archive.namelist()
        if not name.startswith("__MACOSX/")
        and name.casefold().endswith((".xlsx", ".xlsm"))
    ]
    if len(xlsx_names) > MAX_XLSX_FILES:
        raise ValueError("Interfax archive contains too many XLSX workbooks")
    total_uncompressed = 0
    for name in xlsx_names:
        info = archive.getinfo(name)
        total_uncompressed += info.file_size
        if info.file_size > 30 * 1024 * 1024 or total_uncompressed > MAX_UNCOMPRESSED_BYTES:
            raise ValueError("Interfax XLSX archive expansion exceeds safety limits")
        try:
            workbook_bytes = archive.read(name)
            candidates.extend(extract_xlsx_metrics(workbook_bytes))
        except (ValueError, KeyError, OSError):
            continue
    if not candidates:
        raise ValueError("Interfax ZIP contains no readable XLSX financial metrics")
    return tuple(candidates)


def ingest_interfax_statements(
    mappings: tuple[InstrumentIssuerMapping, ...] | list[InstrumentIssuerMapping],
    client: InterfaxDisclosureClient,
    *,
    decision_at: datetime,
    reporting_basis: str = "RAS",
    max_annual_reports: int = 3,
) -> tuple[FinancialStatement, ...]:
    if decision_at.tzinfo is None or decision_at.utcoffset() is None:
        raise ValueError("decision_at must be timezone-aware")
    if reporting_basis not in {"RAS", "IFRS"}:
        raise ValueError("reporting_basis must be RAS or IFRS")
    if not 1 <= max_annual_reports <= 5:
        raise ValueError("max_annual_reports must be between 1 and 5")
    output: list[FinancialStatement] = []
    for mapping in mappings:
        if mapping.disclosure_company_id is None or not mapping.disclosure_company_title:
            raise ValueError(f"{mapping.secid} has no reviewed Interfax company mapping")
        documents = client.list_annual_documents(
            mapping.disclosure_company_id, mapping.disclosure_company_title,
            reporting_basis=reporting_basis,
        )
        eligible = [
            item for item in documents
            if item.published_at <= decision_at
            and item.reporting_year <= decision_at.year
        ][:max_annual_reports]
        for document in eligible:
            snapshot = client.download_archive(document)
            candidates = _archive_candidates(snapshot.content)
            selected = _select_annual_metrics(candidates, document.reporting_year)
            if selected is None:
                raise ValueError(
                    f"{mapping.secid} annual {document.reporting_year} XLSX metrics are incomplete or ambiguous"
                )
            metrics, currency, unit = selected
            year = document.reporting_year
            period_start = datetime(year, 1, 1, tzinfo=timezone.utc)
            period_end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
            output.append(FinancialStatement(
                issuer_id=mapping.issuer.inn,
                instrument=mapping.secid,
                statement_type=reporting_basis,
                period_start=period_start,
                period_end=period_end,
                published_at=document.published_at,
                retrieved_at=snapshot.retrieved_at,
                currency=currency,
                unit=unit,
                metrics=metrics,
                source_url=snapshot.source_url,
                source_hash=snapshot.content_sha256,
                retrieval_url=snapshot.retrieval_url,
            ))
    return tuple(output)
