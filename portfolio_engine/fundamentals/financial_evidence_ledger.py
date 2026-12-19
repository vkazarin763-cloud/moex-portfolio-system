"""Portable evidence ledger for reviewed financial data, not a portfolio.

Export only records accepted by existing review/extraction adapters. Candidate
rows, failed sources and diagnostic scores are not promoted to financial data.
Original document hashes are checked against the bytes from the same run.
The export is research-only; it does not write Supabase or enable trading.
"""
from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from pathlib import Path
import json
import re

REQUIRED = frozenset({"revenue","net_income","total_assets","equity",
                      "total_debt","operating_cash_flow"})
ACCEPTED = {
    "scored", "verified_ifrs_sector_model_required",
    "reviewed_ifrs_sector_model_required", "reviewed_disclosed_non_ifrs",
}


def aware(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Timezone-aware timestamp required")
    return dt


def make_rows(record, snapshot):
    status=record.get("status")
    if status not in ACCEPTED:
        raise ValueError("Record is not reviewed financial evidence")
    ticker=record["ticker"]
    digest=sha256(snapshot.content).hexdigest()
    if (ticker!=snapshot.ticker or digest!=snapshot.digest
            or record.get("source_sha256")!=digest):
        raise ValueError("Original source hash or ticker mismatch")
    if record.get("source_url",record.get("url"))!=snapshot.source["url"]:
        raise ValueError("Original source URL mismatch")
    retrieved=aware(record["retrieved_at"])
    if retrieved!=snapshot.retrieved_at:
        raise ValueError("Retrieval timestamp mismatch")
    basis=record.get("reporting_basis")
    if basis not in {"IFRS","disclosed_consolidated_non_ifrs"}:
        raise ValueError("Unknown reporting basis")
    if (status=="reviewed_disclosed_non_ifrs")!=(basis=="disclosed_consolidated_non_ifrs"):
        raise ValueError("Status and reporting basis conflict")
    if record.get("currency")!="RUB" or record.get("unit")!="million":
        raise ValueError("Explicit RUB million units required")
    method=record.get("extraction_method")
    if not method:
        raise ValueError("Extraction method required")
    values=record["metrics"]
    if {str(year) for year in values}!={"2024","2025"}:
        raise ValueError("Two reviewed annual periods required")
    if len(values)!=2:
        raise ValueError("Duplicate reporting period")
    allowed=status=="scored" and basis=="IFRS" and record.get("quality",{}).get("status")=="scored"
    if status=="scored" and not allowed:
        raise ValueError("Missing or inconsistent verified score")
    rows=[]
    for year,metrics in sorted(values.items(),key=lambda item:int(item[0])):
        if set(metrics)!=REQUIRED or any(type(v) is not int for v in metrics.values()):
            raise ValueError("Six explicit integer metrics required; missing cells never filled")
        if metrics["total_assets"]<=0 or metrics["total_debt"]<0:
            raise ValueError("Invalid assets or debt")
        identity=record.get("issuer_inn",record.get("inn",snapshot.source.get("inn")))
        if identity is not None and not re.fullmatch(r"\d{10}|\d{12}",identity):
            raise ValueError("Invalid issuer identifier format")
        period=int(year)
        # Publication date metadata remains a claim until verified; retrieval
        # is a conservative availability bound for this observed revision.
        key=sha256(f"{ticker}|{period}|{basis}|{digest}".encode()).hexdigest()
        rows.append({
            "evidence_id":key,"instrument":ticker,"issuer_inn":identity,
            "isin":record.get("isin",snapshot.source.get("isin")),
            "identity_evidence_url":record.get("identity_evidence",record.get("identity_url",snapshot.source.get("identity_url"))),
            "reporting_year":period,"period_start":f"{period}-01-01",
            "period_end_exclusive":f"{period+1}-01-01",
            "reporting_basis":basis,"currency":"RUB","unit":"million","metrics":metrics,
            "source_url":snapshot.source["url"],"source_sha256":digest,
            "retrieved_at":retrieved.isoformat(),
            "observed_available_at":retrieved.isoformat(),
            "publication_date_metadata":record.get("published",record.get("published_at_conservative")),
            "publication_evidence_url":record.get("publication_evidence",record.get("publication_url",snapshot.source.get("publication_url"))),
            "extraction_method":method,"review_status":status,
            "reviewed_pages":record.get("reviewed_pages",record.get("pages") if isinstance(record.get("pages"),list) else None),
            "audit_note":record.get("audit_review",record.get("audit")),
            "debt_definition":record.get("total_debt_definition",record.get("debt_definition")),
            "eligible_for_existing_quality_ranking":allowed,
            "ranking_excluded_reason":None if allowed else record.get("ranking_excluded_reason","review_or_sector_model_required"),
            "production_persistence_enabled":False,
        })
    return rows


def export_ledger(records,snapshots,root):
    rows=[]
    rejected=[]
    seen=set()
    for record in records:
        ticker=record["ticker"]
        if ticker in seen:
            raise ValueError("Duplicate ticker in run")
        seen.add(ticker)
        if record.get("status") not in ACCEPTED:
            rejected.append({"ticker":ticker,"reason":record.get("status","unknown")})
            continue
        try:
            rows.extend(make_rows(record,snapshots[ticker]))
        except (ValueError,TypeError,KeyError) as exc:
            rejected.append({"ticker":ticker,"reason":str(exc)[:240]})
    summary={
        "schema_version":1,
        "reviewed_issuers":len({row["instrument"] for row in rows}),
        "annual_records":len(rows),
        "rankable_issuers":len({row["instrument"] for row in rows if row["eligible_for_existing_quality_ranking"]}),
        "manual_review_issuers":len({row["instrument"] for row in rows if row["extraction_method"].startswith(("manual_","reviewed_"))}),
        "production_persistence_enabled":False,
        "records":rows,"not_exported":rejected,
    }
    Path(root,"reviewed_financial_evidence.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print("FINANCIAL_EVIDENCE_LEDGER",json.dumps({k:v for k,v in summary.items() if k!="records"},ensure_ascii=False))
    return summary
