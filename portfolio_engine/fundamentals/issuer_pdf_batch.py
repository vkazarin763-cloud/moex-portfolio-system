"""Independent issuer PDF batch. Download real bytes, archive evidence, fail closed.

NVTK is a manually reviewed, separately labelled non-IFRS snapshot.
HYDR is a reviewed IFRS extraction pilot. Other sources remain discovery candidates.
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
# Catalog owns the original report URLs.
from portfolio_engine.fundamentals.issuer_document_collector import collect_catalog, load_catalog
SOURCES = {issuer["ticker"]: issuer["sources"][0] for issuer in load_catalog() if issuer["ticker"] != "PHOR"}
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



# Manually inspected official source pages 7, 8 and 10. The prior CI download
# had this digest; an altered source must be reviewed again. This is not
# automated PDF extraction and must never be labelled full IFRS.
NVTK_SNAPSHOT_SHA256 = "598acd0a2660bf8c04e0ae5f0c08d8530d5228faad0191ad33eaf57e46219e90"
HYDR_REVIEWED = {
    2025: {"revenue": 663772, "net_income": 117839, "total_assets": 1756059,
           "equity": 703593, "total_debt": 771534, "operating_cash_flow": 157264},
    2024: {"revenue": 579817, "net_income": -61162, "total_assets": 1365732,
           "equity": 585304, "total_debt": 564474, "operating_cash_flow": 117195},
}


def reviewed_nv_snapshot(digest):
    if digest != NVTK_SNAPSHOT_SHA256:
        raise ValueError("NVTK document version changed: new visual review required")
    return {
        "status": "reviewed_disclosed_non_ifrs",
        "reporting_basis": "disclosed_consolidated_non_ifrs",
        "extraction_method": "manual_visual_review_of_official_report",
        "metrics": NVTK_REVIEWED,
        "reviewed_pages": [7, 8, 10],
        "audit_review": "Auditor states disclosed report is not IFRS because required disclosures are omitted; separate full IFRS report exists.",
        "ranking_excluded_reason": "not_full_ifrs",
    }


def financial_columns(page):
    """Separate label/note and two financial columns by reviewed page geometry.

    For the current RusHydro report only; no guessing a missing cell.
    """
    words = sorted(page.get_text("words"), key=lambda w: ((w[1]+w[3])/2, w[0]))
    groups = []
    for word in words:
        y = (word[1]+word[3])/2
        if not groups or abs(y-groups[-1][0]) > 2.5:
            groups.append((y, [word]))
        else:
            groups[-1][1].append(word)
    result = []
    for _, words in groups:
        parts = [[], [], []]
        for w in sorted(words, key=lambda w:w[0]):
            x = ((w[0]+w[2])/2-page.rect.x0)/page.rect.width
            if x < .58:
                parts[0].append(w[4])
            elif .70 <= x < .85:
                parts[1].append(w[4])
            elif .85 <= x < .97:
                parts[2].append(w[4])
        result.append(tuple(" ".join(part) for part in parts))
    return result


def column_pair(rows, label):
    values = []
    for name, first, second in rows:
        if " ".join(name.casefold().split()) != label.casefold():
            continue
        if not re.fullmatch(NUMBER, first) or not re.fullmatch(NUMBER, second):
            continue
        values.append((number(first), number(second)))
    if len(values) != 1:
        raise ValueError(f"{label}: expected one complete financial row, found {len(values)}")
    return values[0]


def hydr_metrics(balance, income, cash, debt_note):
    assets = column_pair(balance, "ИТОГО АКТИВЫ")
    equity = column_pair(balance, "ИТОГО КАПИТАЛ")
    long_debt = column_pair(balance, "Долгосрочные заемные средства")
    short_debt = column_pair(balance, "долгосрочных заемных средств")
    revenue = column_pair(income, "Выручка")
    profit = column_pair(income, "Прибыль / (убыток) за год")
    cash_pair = column_pair(cash, "деятельности")
    # Note 19 explicitly separates lease liabilities from borrowings.
    leases = column_pair(debt_note, "Обязательства по аренде")
    result = {
        year: dict(zip(
            ("revenue", "net_income", "total_assets", "equity", "total_debt", "operating_cash_flow"),
            (revenue[i], profit[i], assets[i], equity[i],
             long_debt[i]+short_debt[i]-leases[i], cash_pair[i]),
        )) for i,year in enumerate((2025, 2024))
    }
    if result != HYDR_REVIEWED:
        raise ValueError("HYDR values differ from reviewed primary statements and note 19")
    return result



MTSS_REVIEWED = {
    2025: {"revenue": 807186, "net_income": 38637, "total_assets": 1768424,
           "equity": 16958, "total_debt": 713057, "operating_cash_flow": 274431},
    2024: {"revenue": 703741, "net_income": 51300, "total_assets": 1516963,
           "equity": -11234, "total_debt": 671779, "operating_cash_flow": 158959},
}

# Match exact row labels, with optional explicitly expected note number.
# Commas are thousands separators in the original report.
MTS_NUMBER = r"(?:\(?-?\d{1,3}(?:,\d{3})+\)?|\(?-?\d+\)?)"

def mts_pairs(rows, label, *, notes=None, count=1):
    note_pattern = r"\s+" + re.escape(notes) if notes else ""
    pattern = re.compile(r"^" + re.escape(label) + note_pattern + r"\s+(" + MTS_NUMBER + r")\s+(" + MTS_NUMBER + r")$", re.I)
    matches = [pattern.fullmatch(" ".join(row.split())) for row in rows]
    values = [(number(m[1]), number(m[2])) for m in matches if m]
    if len(values) != count:
        raise ValueError(f"{label}: expected {count} rows, found {len(values)}")
    return values

def mts_metrics(assets_page, capital_page, income_page, cash_page):
    assets = mts_pairs(assets_page, "ИТОГО АКТИВЫ")[0]
    equity = mts_pairs(capital_page, "Итого капитал")[0]
    parent_equity = mts_pairs(capital_page, "Капитал акционеров Компании")[0]
    debt = mts_pairs(capital_page, "Долговые обязательства", notes="23", count=2)
    revenue = mts_pairs(income_page, "Выручка", notes="5,6")[0]
    profit = mts_pairs(income_page, "Прибыль за год")[0]
    cash = mts_pairs(cash_page, "Чистый приток денежных средств от операционной деятельности")[0]
    metrics = {year: dict(zip(
        ("revenue","net_income","total_assets","equity","total_debt","operating_cash_flow"),
        (revenue[i],profit[i],assets[i],equity[i],debt[0][i]+debt[1][i],cash[i])
    )) for i,year in enumerate((2025,2024))}
    if metrics != MTSS_REVIEWED or parent_equity != (-11717,-37679):
        raise ValueError("MTSS values differ from independently reviewed IFRS tables")
    return metrics, dict(zip((2025,2024),parent_equity))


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


def inspect_one(ticker, meta, snapshot):
    import pymupdf
    content, retrieved = snapshot.content, snapshot.retrieved_at
    digest = snapshot.digest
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
        result["primary_page_text_chars"] = {
            str(i+1): len(doc[i].get_text().strip()) for i in range(min(12,len(doc)))
        }
        if ticker in {"YDEX","PLZL"}:
            from portfolio_engine.fundamentals.reviewed_pdf_evidence import reviewed_record
            try:
                result.update(reviewed_record(snapshot))
            except ValueError as exc:
                result["status"]="downloaded_review_required"
                result["error"]=str(exc)
        elif ticker == "HYDR" and snapshot.source["url"] != SOURCES[ticker]["url"]:
            from portfolio_engine.fundamentals.scan_metric_review import verify_hydr
            try:
                metrics,evidence=verify_hydr(snapshot,ROOT)
                if metrics!=HYDR_REVIEWED:
                    raise ValueError("OCR-derived financial values differ from reviewed reference")
                # The exact publication date of the alternate PDF is not
                # established. Use first observed availability, not an assumed
                # earlier publication date from another file revision.
                meta={**meta,"inn":"2460066195","isin":"RU000A0JPKH7",
                      "published":retrieved.astimezone(ZoneInfo("Europe/Moscow")).date().isoformat()}
                # Do not backdate or move retrieved_at into the future.
                statements=tuple(FinancialStatement(
                    issuer_id=meta["inn"],instrument=ticker,statement_type="IFRS",
                    period_start=datetime(year,1,1,tzinfo=timezone.utc),
                    period_end=datetime(year+1,1,1,tzinfo=timezone.utc),
                    published_at=retrieved,retrieved_at=retrieved,currency="RUB",unit="million",
                    metrics={k:Decimal(v) for k,v in values.items()},source_url=meta["url"],source_hash=digest
                ) for year,values in sorted(metrics.items()))
                result["metrics"]=metrics
                result["metric_evidence"]=evidence
                result["quality"]=asdict(score_fundamental_quality(ticker,statements,decision_at=retrieved))
                result["status"]=result["quality"]["status"]
                result["reporting_basis"]="IFRS"
                result["availability_at"]=retrieved.isoformat()
                result["publication_precision"]="observed_only"
                result["audit_review"]="unmodified opinion cross-checked against reviewed original and scan"
                result["extraction_method"]="bounded_ocr_exact_reviewed_rows"
                result["total_debt_definition"]="short and long borrowings less lease liabilities"
            except Exception as exc:
                result["status"]="downloaded_parse_blocked"
                result["error"]=f"{type(exc).__name__}: {exc}"
        elif snapshot.source["url"] != SOURCES[ticker]["url"]:
            result["status"] = "downloaded_alternate_source_review_required"
        elif ticker == "NVTK":
            try:
                result.update(reviewed_nv_snapshot(digest))
            except ValueError as exc:
                result["status"] = "downloaded_review_required"
                result["error"] = str(exc)
        elif ticker == "MTSS":
            try:
                if len(doc) != 89:
                    raise ValueError("Unexpected MTS report page count")
                audit = " ".join(doc[2].get_text().casefold().split())
                if not all(token in audit for token in ("мобильные телесистемы","по нашему мнению","мсфо","2025")):
                    raise ValueError("MTS audit identity or IFRS opinion not verified")
                pages = [doc[i] for i in (8,9,10,13)]
                for page in pages:
                    heading = " ".join(page.get_text().casefold().split())
                    if not all(token in heading for token in ("мобильные телесистемы","2025","2024","миллионах российских рублей")):
                        raise ValueError("MTS primary page identity, years or units not verified")
                rows = [rows_from_page(page) for page in pages]
                metrics,parent_equity = mts_metrics(*rows)
                result["metrics"] = metrics
                result["parent_equity"] = parent_equity
                result["reporting_basis"] = "IFRS"
                result["audit_review"] = "unmodified IFRS opinion"
                result["extraction_method"] = "automatic_pdf_text_with_reviewed_row_validation"
                result["status"] = "verified_ifrs_sector_model_required"
                result["ranking_excluded_reason"] = "mixed_telecom_banking_group_with_negative_parent_equity"
                result["total_debt_definition"] = "current and noncurrent debt obligations; excludes leases and separately reported bank deposits and obligations"
                result["diagnostic_quality"] = normalized_score(ticker,meta,metrics,digest,retrieved)
            except Exception as exc:
                result["status"] = "downloaded_parse_blocked"
                result["error"] = f"{type(exc).__name__}: {exc}"
        elif ticker == "HYDR":
            try:
                if len(doc) != 71:
                    raise ValueError("Unexpected HYDR report page count")
                cover = " ".join(doc[0].get_text().casefold().split())
                audit = " ".join(doc[2].get_text().casefold().split())
                if "русгидро" not in cover or "2025" not in cover or "мсфо" not in cover:
                    raise ValueError("HYDR report identity or basis not verified")
                if "по нашему мнению" not in audit or "мсфо" not in audit:
                    raise ValueError("HYDR audit opinion not recognized")
                pages = [doc[i] for i in (9,10,12,53)]
                for page in pages[:3]:
                    heading = " ".join(page.get_text().casefold().split())
                    if not all(token in heading for token in ("русгидро","2025","2024","млн российских рублей")):
                        raise ValueError("HYDR primary page identity, years or units not verified")
                columns = [financial_columns(page) for page in pages]
                # Provide bounded diagnostic output only for the selected tables.
                (ROOT/"HYDR_columns.json").write_text(json.dumps(columns,ensure_ascii=False),encoding="utf-8")
                metrics = hydr_metrics(*columns)
                result["metrics"] = metrics
                result["quality"] = normalized_score(ticker,meta,metrics,digest,retrieved)
                result["status"] = result["quality"]["status"]
                result["reporting_basis"] = "IFRS"
                result["audit_review"] = "unmodified opinion on IFRS statements"
                result["total_debt_definition"] = "long- and short-term borrowings less lease liabilities (note 19)"
            except Exception as exc:
                result["status"] = "downloaded_parse_blocked"
                result["error"] = f"{type(exc).__name__}: {exc}"

    return result


def main():
    ROOT.mkdir(exist_ok=True)
    snapshots, inventory = collect_catalog(ROOT)
    from portfolio_engine.fundamentals.pdf_metric_candidates import discover_candidates
    records = []
    candidate_inventory = []
    for item in inventory["records"]:
        ticker=item["ticker"]
        snapshot=snapshots.get(ticker)
        if snapshot is None:
            records.append({"ticker":ticker,"status":"failed","attempts":item["attempts"]})
            continue
        try:
            candidate_report=discover_candidates(snapshot.content,source_sha256=snapshot.digest)
            (ROOT/f"{ticker}_metric_candidates.json").write_text(json.dumps(candidate_report,ensure_ascii=False,indent=2),encoding="utf-8")
            brief={k:v for k,v in candidate_report.items() if k!="candidates"}
            candidate_inventory.append({"ticker":ticker,**brief})
            # Keep log output bounded; show a few original matching rows for review.
            print("METRIC_CANDIDATES",json.dumps({"ticker":ticker,**brief,
                "examples":{k:v[:2] for k,v in candidate_report["candidates"].items()}},ensure_ascii=False))
        except Exception as exc:
            candidate_inventory.append({"ticker":ticker,"status":"candidate_extraction_failed","error":str(exc)[:240]})
        try:
            if ticker == "PHOR":
                issuer_pdf_pilot.main(snapshot=snapshot)
                phor=json.loads(Path("phor_2025_pilot.json").read_text())
                records.append({**phor,"ticker":ticker,"status":"scored","reporting_basis":"IFRS",
                                "extraction_method":"automatic_pdf_text_with_reviewed_row_validation"})
            else:
                records.append(inspect_one(ticker,snapshot.source,snapshot))
        except Exception as exc:
            records.append({"ticker":ticker,"status":"downloaded_parse_blocked",
                            "source_sha256":snapshot.digest,"error":str(exc)[:240]})
    (ROOT/"candidate_inventory.json").write_text(json.dumps(candidate_inventory,ensure_ascii=False,indent=2),encoding="utf-8")
    # Adapter contract: existing successfully reviewed records all use
    # explicitly reviewed RUB million units. Never annotate failed candidates.
    for record in records:
        if record.get("status") in {"scored","verified_ifrs_sector_model_required","reviewed_ifrs_sector_model_required","reviewed_disclosed_non_ifrs"}:
            record.setdefault("currency","RUB")
            record.setdefault("unit","million")
            if record["ticker"]=="HYDR":
                record.setdefault("inn","2460066195")
                record.setdefault("isin","RU000A0JPKH7")
    from portfolio_engine.fundamentals.financial_evidence_ledger import export_ledger
    ledger=export_ledger(records,snapshots,ROOT)
    ranked = sorted((x for x in records if x["status"]=="scored"),
                    key=lambda x:Decimal(x["quality"]["score"]),reverse=True)
    summary = {"attempted":len(records), "scored":len(ranked),
               "verified_ifrs_sector_model_required":sum(x["status"]=="verified_ifrs_sector_model_required" for x in records),
               "downloaded":inventory["downloaded"],
               "reviewed_financial_issuers":ledger["reviewed_issuers"],
               "reviewed_annual_records":ledger["annual_records"],
               "ranked":[{"ticker":x["ticker"],"score":x["quality"]["score"]} for x in ranked],
               "records":records,"real_orders_enabled":False,"persist":False}
    output=json.dumps(summary,ensure_ascii=False,indent=2,default=str)
    (ROOT/"batch_summary.json").write_text(output,encoding="utf-8")
    print(output)
    if not ranked:
        raise RuntimeError("No verified scores in batch")


if __name__=="__main__":
    main()
