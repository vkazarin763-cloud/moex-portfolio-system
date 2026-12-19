"""Catalog-driven evidence collection. No financial scoring, broker or DB access."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlparse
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
})


def validate_url(url):
    p = urlparse(url)
    if (p.scheme != "https" or p.hostname not in ALLOWED_HOSTS
            or p.username or p.password or p.port not in (None,443)
            or p.fragment):
        raise ValueError("Unapproved report URL")
    if p.hostname == "storage.yandexcloud.net" and not p.path.startswith("/storage.rushydro.ru/"):
        raise ValueError("Unapproved shared-storage path")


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
            if source["url"] in urls or source["kind"] not in {"financial_statements","annual_report"}:
                raise ValueError("Duplicate or unknown source")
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


def collect_one(issuer, root):
    ticker=issuer["ticker"]
    attempts=[]
    for source in issuer["sources"]:
        try:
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
            attempts.append({"url":source["url"],"status":"failed","error":f"{type(exc).__name__}: {exc}"[:240]})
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
