"""Independent issuer PDF batch. Download real bytes, archive evidence, fail closed.

NVTK has reviewed 2025/2024 values from pages 7, 8 and 10 of the signed
disclosed financial statements. Other reports remain discovery candidates until
their exact table structure, units, audit opinion and rows are reviewed.
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import json
import re
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import requests

from portfolio_engine.fundamentals.quality_scoring import score_fundamental_quality
from portfolio_engine.fundamentals.statements import FinancialStatement
from portfolio_engine.fundamentals import issuer_pdf_pilot

ROOT = Path("issuer_pdf_evidence")
MAX_BYTES = 35 * 1024 * 1024
SOURCES = {
    "NVTK": {
        "url": "https://www.novatek.ru/common/upload/doc/Novatek_FS_12m2025_RUS.pdf",
        "publication_url": "https://www.novatek.ru/ru/investors/events/?id_4=7574",
        "published": "2026-02-11",
        "identity_url": "https://www.moex.com/ru/listing/securities-cards.aspx?code=1-02-00268-E",
        "inn": "6316031581", "isin": "RU000A0DKVS5",
    },
    "ALRS": {
        "url": "https://www.alrosa.ru/upload/iblock/620/obrrs2cz6mzdxhmrej55992zgbmjklr0/ALROSA%20IFRS%202025%20RUS%20%28%D1%80%D0%B0%D1%81%D0%BA%D1%80%D1%8B%D0%B2%D0%B0%D0%B5%D0%BC%D0%B0%D1%8F%29.pdf",
        "publication_url": "https://www.alrosa.ru/investors/results-reports/finance/2025/",
        "published": "2026-02-27",
    },
    "NLMK": {
        "url": "https://www.nlmk.com/upload/iblock/42d/b1yrpmmy7ibgn3x249n41dxjhg3b6vzf/NLMK_IFRS_FS_4Q_2025_RUB_RUS_publichnaya_signed_on_the_original.pdf",
        "publication_url": "https://www.nlmk.com/ru/about/governance/regulatory-disclosure/financial-statements/",
        "published": "2026-03-26",
        "identity_url": "https://www.moex.com/ru/stocks/nlmk",
        "inn": "4823006703", "isin": "RU0009046452",
    },
}
# Original table figures (RUB million), including total group profit, not
# profit attributable to the parent alone. Debt excludes lease liabilities.
NVTK_REVIEWED = {
    2025: {"revenue": 1445593, "net_income": 186033, "total_assets": 3589106,
           "equity": 2842305, "total_debt": 298655, "operating_cash_flow": 503328},
    2024: {"revenue": 1545851, "net_income": 500211, "total_assets": 3740785,
           "equity": 2848001, "total_debt": 320043, "operating_cash_flow": 357142},
}
# In the signed Novatek PDF thousands are separated by apostrophes.
NUMBER = r"(?:\(?-?\d{1,3}(?:['’ʼ\u00a0\u202f ]\d{3})+\)?|\(?-?\d+\)?)"


def download(url: str) -> tuple[bytes, datetime]:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {
        "www.novatek.ru", "www.alrosa.ru", "www.nlmk.com",
    }:
        raise ValueError("Unreviewed source host")
    with requests.get(url, timeout=(15, 45), stream=True, allow_redirects=False) as response:
        if response.status_code != 200:
            raise RuntimeError(f"HTTP {response.status_code}")
        data = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            data.extend(chunk)
            if len(data) > MAX_BYTES:
                raise ValueError("PDF exceeds size limit")
    if not data.startswith(b"%PDF-"):
        raise ValueError("Response is not PDF")
    return bytes(data), datetime.now(timezone.utc)


def number(value: str) -> int:
    negative = value.startswith("(") or value.startswith("-")
    digits = re.sub(r"\D", "", value)
    if not digits:
        raise ValueError("Missing number")
    return int(digits) * (-1 if negative else 1)


def row_pair(rows: list[str], label: str) -> tuple[int, int]:
    pattern = re.compile(r"^" + re.escape(label) + r"\s+(" + NUMBER + r")\s+(" + NUMBER + r")$", re.I)
    matches = [pattern.fullmatch(" ".join(row.split())) for row in rows]
    values = [(number(m[1]), number(m[2])) for m in matches if m]
    if len(values) != 1:
        raise ValueError(f"{label}: expected exactly one two-column row, found {len(values)}")
    return values[0]


def rows_from_page(page) -> list[str]:
    words = sorted(page.get_text("words"), key=lambda w: ((w[1]+w[3])/2, w[0]))
    groups = []
    for word in words:
        y = (word[1]+word[3])/2
        if not groups or abs(y-groups[-1][0]) > 2.5:
            groups.append((y, [word]))
        else:
            groups[-1][1].append(word)
    return [" ".join(w[4] for w in sorted(words, key=lambda w:w[0])) for _, words in groups]


def nvtk_metrics(balance: list[str], income: list[str], cash: list[str]) -> dict:
    assets = row_pair(balance, "Итого активы")
    equity = row_pair(balance, "Итого капитал")
    long_debt = row_pair(balance, "Долгосрочные заемные средства")
    short_debt = row_pair(balance, "Текущая часть долгосрочных заемных средств")
    revenue = row_pair(income, "Итого выручка от реализации")
    profit = row_pair(income, "Прибыль")
    # Two-line label: the numeric columns occur on the second line.
    cash_pair = row_pair(cash, "полученные от операционной деятельности")
    result = {
        year: dict(zip(
            ("revenue", "net_income", "total_assets", "equity", "total_debt", "operating_cash_flow"),
            (revenue[i], profit[i], assets[i], equity[i], long_debt[i]+short_debt[i], cash_pair[i]),
        )) for i, year in enumerate((2025, 2024))
    }
    if result != NVTK_REVIEWED:
        raise ValueError("NVTK extracted values differ from independently reviewed tables")
    return result


def normalized_score(ticker, meta, metrics, digest, retrieved_at):
    published = datetime.fromisoformat(meta["published"]+"T23:59:59").replace(
        tzinfo=ZoneInfo("Europe/Moscow"))
    statements = tuple(
        FinancialStatement(
            issuer_id=meta["inn"], instrument=ticker, statement_type="IFRS",
            period_start=datetime(year, 1, 1, tzinfo=timezone.utc),
            period_end=datetime(year+1, 1, 1, tzinfo=timezone.utc),
            published_at=published, retrieved_at=retrieved_at, currency="RUB", unit="million",
            metrics={k: Decimal(v) for k,v in values.items()}, source_url=meta["url"],
            source_hash=digest,
        ) for year,values in sorted(metrics.items())
    )
    return asdict(score_fundamental_quality(ticker, statements, decision_at=retrieved_at))


def inspect_one(ticker, meta):
    import pymupdf
    content, retrieved = download(meta["url"])
    (ROOT/f"{ticker}_2025.pdf").write_bytes(content)
    digest = sha256(content).hexdigest()
    result = {"ticker":ticker, **meta, "source_sha256":digest,
              "retrieved_at":retrieved.isoformat(), "bytes":len(content)}
    with pymupdf.open(stream=content, filetype="pdf") as doc:
        result["pages"] = len(doc)
        result["first_page_text_chars"] = len(doc[0].get_text())
        result["status"] = "downloaded_unreviewed"
        # Save bounded text diagnostics to identify exact primary-table rows.
        diagnostic = []
        for i in range(min(12, len(doc))):
            diagnostic.append(f"\nPAGE {i+1}\n"+"\n".join(rows_from_page(doc[i])))
        (ROOT/f"{ticker}_primary_pages.txt").write_text("\n".join(diagnostic)[:100000],encoding="utf-8")
        if ticker == "NVTK":
            try:
                if len(doc) != 24:
                    raise ValueError("Unexpected NVTK report page count")
                pages = [doc[i] for i in (6,7,9)]
                for page in pages:
                    normalized = " ".join(page.get_text().casefold().split())
                    if "новатэк" not in normalized or "2025" not in normalized or "2024" not in normalized or "миллионах рублей" not in normalized:
                        raise ValueError("NVTK primary page identity, years or units not verified")
                metrics = nvtk_metrics(*(rows_from_page(page) for page in pages))
                result["metrics"] = metrics
                result["quality"] = normalized_score(ticker,meta,metrics,digest,retrieved)
                result["status"] = result["quality"]["status"]
                result["audit_review"] = "disclosed consolidated report; audit details not fully reviewed"
                result["total_debt_definition"] = "noncurrent borrowings plus current portion of noncurrent borrowings"
            except Exception as exc:
                result["status"] = "downloaded_parse_blocked"
                result["error"] = f"{type(exc).__name__}: {exc}"
    return result


def main():
    ROOT.mkdir(exist_ok=True)
    records = []
    # Keep successful previous issuer as a regression check, not a cached score.
    try:
        issuer_pdf_pilot.main()
        phor = json.loads(Path("phor_2025_pilot.json").read_text())
        records.append({"ticker":"PHOR", "status":"scored", "quality":phor["quality"],
                        "source_sha256":phor["source_sha256"]})
    except Exception as exc:
        records.append({"ticker":"PHOR","status":"failed","error":str(exc)[:240]})
    for ticker,meta in SOURCES.items():
        try:
            records.append(inspect_one(ticker,meta))
        except Exception as exc:
            records.append({"ticker":ticker,"status":"failed","error":f"{type(exc).__name__}: {exc}"[:240]})
    ranked = sorted((x for x in records if x["status"]=="scored"),
                    key=lambda x:Decimal(x["quality"]["score"]),reverse=True)
    summary = {"attempted":len(records), "scored":len(ranked),
               "ranked":[{"ticker":x["ticker"],"score":x["quality"]["score"]} for x in ranked],
               "records":records,"real_orders_enabled":False,"persist":False}
    output=json.dumps(summary,ensure_ascii=False,indent=2,default=str)
    (ROOT/"batch_summary.json").write_text(output,encoding="utf-8")
    print(output)
    if not ranked:
        raise RuntimeError("No verified scores in batch")


if __name__=="__main__":
    main()
