"""Read-only parser/client for issuer document indexes on disclosure.ru.

The portal exposes document rows with a separate publication date. This adapter
stores date precision explicitly and never treats the reporting-period date as
the publication date. It does not parse financial metrics from PDFs yet.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from hashlib import sha256
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo
import re

import requests


BASE_URL = "https://www.disclosure.ru/"
OFFICIAL_HOSTS = {"www.disclosure.ru", "disclosure.ru"}
MOSCOW = ZoneInfo("Europe/Moscow")


class DisclosureIssuerNotFoundError(ValueError):
    """The AK&M disclosure directory has no issuer page for this INN."""


@dataclass(frozen=True)
class DocumentSnapshot:
    source_url: str
    retrieved_at: datetime
    content_sha256: str
    content: bytes


@dataclass(frozen=True)
class DisclosureDocument:
    issuer_name: str
    section: str
    title: str
    published_on: date
    publication_precision: str
    source_page_url: str
    document_url: str
    trigger_on: date | None = None

    @property
    def conservative_published_at(self) -> datetime:
        """End-of-day Moscow timestamp for date-only publication records."""
        return datetime.combine(self.published_on, time(23, 59, 59), MOSCOW)


class _DisclosureHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.issuer_name = ""
        self.sections: list[tuple[str, list[list[tuple[str, list[str]]]]]] = []
        self._section = ""
        self._table_depth = 0
        self._in_doc_table = False
        self._doc_table_depth = 0
        self._current_rows: list[list[tuple[str, list[str]]]] = []
        self._row: list[tuple[str, list[str]]] | None = None
        self._cell_text: list[str] | None = None
        self._cell_links: list[str] | None = None
        self._capture_issuer = False
        self._issuer_text: list[str] = []
        self._heading_text: list[str] = []
        self._heading_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = dict(attrs)
        if tag == "p" and (attrs_dict.get("align") or "").casefold() == "center":
            self._capture_issuer = True
            self._issuer_text = []
        if tag in {"b", "u"} and not self._in_doc_table:
            self._heading_depth += 1
            if self._heading_depth == 1:
                self._heading_text = []
        if tag == "table":
            self._table_depth += 1
            if "doctable" in (attrs_dict.get("class") or "").split():
                self._in_doc_table = True
                self._doc_table_depth = self._table_depth
                self._current_rows = []
        elif self._in_doc_table and tag == "tr" and self._table_depth == self._doc_table_depth:
            self._row = []
        elif self._in_doc_table and tag == "td" and self._row is not None:
            self._cell_text = []
            self._cell_links = []
        elif self._in_doc_table and tag == "a" and self._cell_links is not None:
            href = attrs_dict.get("href")
            if href:
                self._cell_links.append(href)

    def handle_endtag(self, tag: str) -> None:
        if tag == "p" and self._capture_issuer:
            self.issuer_name = " ".join("".join(self._issuer_text).split())
            self._capture_issuer = False
        if tag in {"b", "u"} and self._heading_depth:
            self._heading_depth -= 1
            if self._heading_depth == 0:
                heading = " ".join("".join(self._heading_text).split())
                if heading and len(heading) > 4:
                    self._section = heading.strip(" :")
        if tag == "td" and self._cell_text is not None and self._row is not None:
            cell_text = " ".join("".join(self._cell_text).split())
            self._row.append((cell_text, self._cell_links or []))
            self._cell_text = None
            self._cell_links = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self._current_rows.append(self._row)
            self._row = None
        elif tag == "table":
            if self._in_doc_table and self._table_depth == self._doc_table_depth:
                self.sections.append((self._section, self._current_rows))
                self._current_rows = []
                self._in_doc_table = False
            self._table_depth = max(0, self._table_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._capture_issuer:
            self._issuer_text.append(data)
        if self._heading_depth:
            self._heading_text.append(data)
        if self._cell_text is not None:
            self._cell_text.append(data)


def _parse_date(value: str) -> date | None:
    match = re.search(r"(?<!\d)(\d{2}\.\d{2}\.\d{4})(?!\d)", value)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%d.%m.%Y").date()
    except ValueError:
        return None


def parse_issuer_index(html: str, page_url: str) -> list[DisclosureDocument]:
    if "нет такого эмитента" in html.casefold():
        raise DisclosureIssuerNotFoundError("issuer_not_found_in_akm_disclosure_directory")
    parser = _DisclosureHTMLParser()
    parser.feed(html)
    documents: list[DisclosureDocument] = []
    for section, rows in parser.sections:
        if not rows:
            continue
        header = [cell[0].casefold() for cell in rows[0]]
        publication_index = next(
            (i for i, value in enumerate(header) if "дата опубликования" in value),
            None,
        )
        title_index = next(
            (i for i, value in enumerate(header) if "вид документа" in value),
            1 if len(header) > 1 else None,
        )
        if publication_index is None or title_index is None:
            continue
        trigger_index = next(
            (i for i, value in enumerate(header) if "дата наступления основания" in value),
            None,
        )
        for row in rows[1:]:
            if max(publication_index, title_index) >= len(row):
                continue
            title = row[title_index][0]
            published = _parse_date(row[publication_index][0])
            if not title or not published:
                continue
            trigger = (
                _parse_date(row[trigger_index][0])
                if trigger_index is not None and trigger_index < len(row)
                else None
            )
            links = [link for _, cell_links in row for link in cell_links]
            document_link = next(
                (link for link in links if "GetFileMD5" in link or "GetNews" in link),
                None,
            )
            if not document_link:
                continue
            documents.append(DisclosureDocument(
                issuer_name=parser.issuer_name,
                section=section,
                title=title,
                published_on=published,
                publication_precision="date",
                source_page_url=page_url,
                document_url=urljoin(page_url, document_link),
                trigger_on=trigger,
            ))
    if not documents:
        raise ValueError("no dated issuer documents found; page may be missing or markup changed")
    return documents


class DisclosureRuClient:
    """Fetch issuer document indexes; no credentials and no order capabilities."""

    def __init__(self, session: requests.Session | None = None, timeout: float = 20.0, max_document_bytes: int = 30_000_000) -> None:
        self.session = session or requests.Session()
        self.timeout = timeout
        self.max_document_bytes = max_document_bytes
        if max_document_bytes < 1:
            raise ValueError("max_document_bytes must be positive")
        self.session.headers.setdefault("User-Agent", "MOEX-Portfolio-Research/0.1 (+read-only)")

    @staticmethod
    def issuer_url(inn: str) -> str:
        if not inn.isdigit() or len(inn) not in {10, 12}:
            raise ValueError("issuer INN must contain 10 or 12 digits")
        return urljoin(BASE_URL, f"issuer/{inn}/")

    def list_documents(self, inn: str) -> list[DisclosureDocument]:
        url = self.issuer_url(inn)
        response = self.session.get(url, timeout=self.timeout)
        response.raise_for_status()
        response.encoding = response.apparent_encoding or response.encoding
        return parse_issuer_index(response.text, url)

    def download_snapshot(self, document_url: str) -> DocumentSnapshot:
        """Download a disclosure file without following redirects off-domain."""
        parsed = urlparse(document_url)
        if parsed.scheme != "https" or parsed.hostname not in OFFICIAL_HOSTS:
            raise ValueError("document URL must use the official disclosure.ru HTTPS host")
        response = self.session.get(
            document_url, timeout=self.timeout, stream=True, allow_redirects=False
        )
        try:
            if 300 <= response.status_code < 400:
                raise ValueError("disclosure document redirects are not followed")
            response.raise_for_status()
            final_url = urlparse(getattr(response, "url", document_url))
            if final_url.scheme != "https" or final_url.hostname not in OFFICIAL_HOSTS:
                raise ValueError("disclosure document resolved outside the official host")
            declared_size = response.headers.get("Content-Length")
            if declared_size:
                try:
                    declared_size_int = int(declared_size)
                except (TypeError, ValueError):
                    raise ValueError("disclosure document has an invalid Content-Length") from None
                if declared_size_int < 0:
                    raise ValueError("disclosure document has an invalid Content-Length")
                if declared_size_int > self.max_document_bytes:
                    raise ValueError("disclosure document exceeds configured size limit")
            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > self.max_document_bytes:
                    raise ValueError("disclosure document exceeds configured size limit")
                chunks.append(chunk)
            content = b"".join(chunks)
            if not content:
                raise ValueError("disclosure document download was empty")
            return DocumentSnapshot(
                source_url=document_url,
                retrieved_at=datetime.now(timezone.utc),
                content_sha256=sha256(content).hexdigest(),
                content=content,
            )
        finally:
            response.close()
