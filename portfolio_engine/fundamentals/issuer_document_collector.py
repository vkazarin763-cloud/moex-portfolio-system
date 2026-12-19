"""Catalog-driven evidence collection. No financial scoring, broker or DB access."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlparse, urljoin, urldefrag
from html.parser import HTMLParser
import json
import re

import requests

CATALOG = Path(__file__).with_name("issuer_source_catalog.json")
MAX_BYTES = 35 * 1024 * 1024
MAX_SOURCES = 500
ALLOWED_HOSTS = frozenset({
    "ar2025.phosagro.ru", "www.novatek.ru", "www.alrosa.ru", "www.nlmk.com",
    "storage.yandexcloud.net", "ar2025.rushydro.ru", "storage.ir.mts.ru",
    "www.x5.ru", "sustainability.polyus.com",
    "ir.yandex.ru", "yastatic.net", "www.rusagrogroup.ru", "ir.ozon.com", "ir.ozone.ru",
})


def validate_url(url):
    p = urlparse(url)
    if (p.scheme != "https" or p.hostname not in ALLOWED_HOSTS
            or p.username or p.password or p.port not in (None,443)
            or p.fragment):
        raise ValueError("Unapproved report URL")
    if p.hostname == "storage.yandexcloud.net" and not p.path.startswith("/storage.rushydro.ru/"):
        raise ValueError("Unapproved shared-storage path")
    if p.hostname == "yastatic.net" and not p.path.startswith("/s3/ir-docs/"):
        raise ValueError("Unapproved Yandex storage path")


def load_catalog(path=CATALOG):
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1 or payload.get("reporting_year") != 2025:
        raise ValueError("Unsupported catalog schema or pilot year")
    issuers = payload["issuers"]
    if not isinstance(issuers,list) or not 1 <= len(issuers) <= MAX_SOURCES:
        raise ValueError("Invalid catalog size")
    tickers = set()
    for issuer in issuers:
        ticker = issuer["ticker"]
        if not isinstance(ticker,str) or not re.fullmatch(r"[A-Z0-9]{1,20}",ticker) or ticker in tickers:
            raise ValueError("Invalid or duplicate ticker")
        tickers.add(ticker)
        sources=issuer["sources"]
        if not isinstance(sources,list) or not 1 <= len(sources) <= 3:
            raise ValueError("Invalid source count")
        urls=set()
        for source in sources:
            validate_url(source["url"])
            if source["url"] in urls or source["kind"] not in {"financial_statements","annual_report","report_index"}:
                raise ValueError("Duplicate or unknown source")
            if source["kind"] == "report_index":
                if not source.get("label") or not source.get("document_hosts"):
                    raise ValueError("Index requires an exact label and approved document hosts")
                if not set(source["document_hosts"]).issubset(ALLOWED_HOSTS):
                    raise ValueError("Unapproved index document host")
            urls.add(source["url"])
    return issuers


@dataclass(frozen=True)
class Snapshot:
    ticker: str
    source: dict
    content: bytes
    retrieved_at: datetime
    digest: str
    file_path: str
    page_count: int
    page_text_chars: tuple[int,...]
    format_hint: str


def fetch_bytes(url, *, get=None):
    validate_url(url)
    get = get or requests.get
    with get(url,timeout=(12,35),stream=True,allow_redirects=False) as response:
        if response.status_code != 200:
            raise RuntimeError(f"HTTP {response.status_code}")
        data=bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            data.extend(chunk)
            if len(data)>MAX_BYTES:
                raise ValueError("PDF size limit exceeded")
    if not data.startswith(b"%PDF-"):
        raise ValueError("Response is not PDF")
    return bytes(data)


def classify_text_counts(counts):
    if not counts:
        raise ValueError("No pages")
    readable=sum(n>=100 for n in counts)
    if readable==0:
        return "image_or_textless"
    if readable==len(counts):
        return "text"
    return "mixed_text_and_textless"


def inspect_pdf(content):
    import pymupdf
    with pymupdf.open(stream=content,filetype="pdf") as doc:
        if doc.is_encrypted or not 1 <= len(doc) <= 1000:
            raise ValueError("Encrypted or unexpected PDF size")
        # Sample only. It is not a determination of reporting basis,
        # audit quality or completeness of the financial statements.
        counts=tuple(len(doc[i].get_text().strip()) for i in range(min(16,len(doc))))
        return len(doc),counts,classify_text_counts(counts)



MAX_HTML_BYTES = 4 * 1024 * 1024


class ReportLinks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.href = None
        self.label = []
        self.base = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "base" and self.base is None:
            self.base = attrs.get("href")
        if tag == "a":
            self.href = attrs.get("href")
            self.label = []

    def handle_data(self, data):
        if self.href is not None:
            self.label.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.href is not None:
            self.links.append((self.href," ".join(self.label)))
            self.href = None
            self.label = []


def normalized_label(value):
    return " ".join(value.casefold().replace("ё","е").split())


def discover_pdf(html, source):
    """Match reviewed annual report link text, not a financial statement claim."""
    parser = ReportLinks()
    parser.feed(html)
    base = source["url"]
    if parser.base:
        candidate_base = urldefrag(urljoin(base,parser.base))[0]
        validate_url(candidate_base)
        if urlparse(candidate_base).hostname != urlparse(base).hostname:
            raise ValueError("Cross-host base tag")
        base = candidate_base
    label = normalized_label(source["label"])
    matches = set()
    for href,text in parser.links:
        if normalized_label(text) != label:
            continue
        url = urldefrag(urljoin(base,href))[0]
        p = urlparse(url)
        if p.hostname not in source["document_hosts"] or not p.path.lower().endswith(".pdf"):
            continue
        validate_url(url)
        matches.add(url)
    if len(matches) != 1:
        raise ValueError(f"Expected one approved annual PDF link, found {len(matches)}")
    return next(iter(matches))


def resolve_index(source):
    validate_url(source["url"])
    with requests.get(source["url"],timeout=(12,35),stream=True,allow_redirects=False) as response:
        if response.status_code != 200:
            raise RuntimeError(f"Index HTTP {response.status_code}")
        data=bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            data.extend(chunk)
            if len(data)>MAX_HTML_BYTES:
                raise ValueError("Index page exceeds size limit")
        html=bytes(data).decode(response.encoding or "utf-8",errors="replace")
    resolved=discover_pdf(html,source)
    return {**source,"url":resolved,"kind":"financial_statements",
            "discovery_index":source["url"],"index_sha256":sha256(data).hexdigest(),
            "index_label":source["label"]}


def collect_one(issuer, root):
    ticker=issuer["ticker"]
    attempts=[]
    for source in issuer["sources"]:
        original_url=source["url"]
        try:
            if source.get("kind") == "report_index":
                source=resolve_index(source)
            content=fetch_bytes(source["url"])
            at=datetime.now(timezone.utc)
            digest=sha256(content).hexdigest()
            path=root/f"{ticker}_{digest}.pdf"
            path.write_bytes(content)
            pages,counts,hint=inspect_pdf(content)
            snapshot=Snapshot(ticker,source,content,at,digest,str(path),pages,counts,hint)
            attempts.append({"url":source["url"],"status":"downloaded","source_sha256":digest})
            return snapshot,attempts
        except Exception as exc:
            attempts.append({"url":original_url,"resolved_url":source["url"],"status":"failed","error":f"{type(exc).__name__}: {exc}"[:240]})
    return None,attempts


def collect_catalog(root, *, catalog=CATALOG, workers=4):
    root=Path(root)
    root.mkdir(parents=True,exist_ok=True)
    issuers=load_catalog(catalog)
    if not 1<=workers<=4:
        raise ValueError("Worker limit is four")
    snapshots={}
    records=[]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for issuer,(snapshot,attempts) in zip(issuers,pool.map(lambda x:collect_one(x,root),issuers)):
            ticker=issuer["ticker"]
            record={"ticker":ticker,"attempts":attempts,"status":"failed"}
            if snapshot:
                snapshots[ticker]=snapshot
                record.update(status="downloaded",source=snapshot.source,source_sha256=snapshot.digest,
                              retrieved_at=snapshot.retrieved_at.isoformat(),bytes=len(snapshot.content),
                              file_path=snapshot.file_path,page_count=snapshot.page_count,
                              sampled_page_text_chars=snapshot.page_text_chars,format_hint=snapshot.format_hint)
            records.append(record)
    inventory={"catalog_issuers":len(issuers),"downloaded":len(snapshots),
               "failed":len(issuers)-len(snapshots),"records":records,
               "scope":"catalog_only_not_entire_moex","financial_analysis_performed":False}
    (root/"collection_inventory.json").write_text(json.dumps(inventory,ensure_ascii=False,indent=2),encoding="utf-8")
    print("COLLECTION_INVENTORY",json.dumps(inventory,ensure_ascii=False))
    return snapshots,inventory
