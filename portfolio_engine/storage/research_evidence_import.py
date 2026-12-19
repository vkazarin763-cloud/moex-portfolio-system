"""Import verified research ledger into the isolated append-only Supabase table.

No portfolio/assessment/order tables are touched. Default is validation only.
An explicit --apply, the exact project URL, and server credentials are required.
"""
from __future__ import annotations

import argparse
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re

import requests

TABLE = "ls_research_financial_evidence"
PROJECT_URL = "https://hbvyrznthzpstutcriuw.supabase.co"
ACCEPTED = {"scored","verified_ifrs_sector_model_required",
            "reviewed_ifrs_sector_model_required","reviewed_disclosed_non_ifrs"}
REQUIRED = {"revenue","net_income","total_assets","equity","total_debt","operating_cash_flow"}
KEY = ("instrument","reporting_year","reporting_basis","source_sha256")


def load_payload(root, run_id, commit):
    root=Path(root)
    if not isinstance(run_id,int) or run_id<=0 or not re.fullmatch(r"[a-f0-9]{40}",commit):
        raise ValueError("Invalid run provenance")
    data=json.loads((root/"reviewed_financial_evidence.json").read_text(encoding="utf-8"))
    if data["schema_version"]!=1 or data.get("production_persistence_enabled") is not False:
        raise ValueError("Expected research-only ledger")
    result=[]
    seen=set()
    for row in data["records"]:
        ticker=row["instrument"]
        year=row["reporting_year"]
        basis=row["reporting_basis"]
        digest=row["source_sha256"]
        status=row["review_status"]
        if not re.fullmatch(r"[A-Z0-9]{1,20}",ticker) or not re.fullmatch(r"[a-f0-9]{64}",digest):
            raise ValueError("Invalid source identity")
        if year not in (2024,2025) or basis not in ("IFRS","disclosed_consolidated_non_ifrs") or status not in ACCEPTED:
            raise ValueError("Unsupported period or review status")
        if (status=="reviewed_disclosed_non_ifrs")!=(basis=="disclosed_consolidated_non_ifrs"):
            raise ValueError("Reporting basis mismatch")
        if row["currency"]!="RUB" or row["unit"]!="million" or row["production_persistence_enabled"] is not False:
            raise ValueError("Unexpected units or production flag")
        if row["evidence_id"]!=sha256(f"{ticker}|{year}|{basis}|{digest}".encode()).hexdigest():
            raise ValueError("Evidence ID mismatch")
        source_file=root/f"{ticker}_{digest}.pdf"
        if source_file.stat().st_size>35*1024*1024 or sha256(source_file.read_bytes()).hexdigest()!=digest:
            raise ValueError("Original PDF hash mismatch")
        metrics=row["metrics"]
        if set(metrics)!=REQUIRED or any(type(v) is not int for v in metrics.values()):
            raise ValueError("Incomplete or noninteger metrics")
        if metrics["total_assets"]<=0 or metrics["total_debt"]<0:
            raise ValueError("Invalid metrics")
        at=datetime.fromisoformat(row["retrieved_at"])
        if at.tzinfo is None or at.utcoffset() is None or row["observed_available_at"]!=row["retrieved_at"]:
            raise ValueError("Unverified availability timestamp")
        eligible=row["eligible_for_existing_quality_ranking"]
        if type(eligible) is not bool or eligible!=(status=="scored" and basis=="IFRS"):
            raise ValueError("Ranking flag mismatch")
        key=(ticker,year,basis,digest)
        if key in seen: raise ValueError("Duplicate evidence key")
        seen.add(key)
        if not row.get("extraction_method") or not row["source_url"].startswith("https://"):
            raise ValueError("Missing extraction provenance")
        result.append(dict(
            instrument=ticker,reporting_year=year,reporting_basis=basis,source_sha256=digest,
            source_url=row["source_url"],retrieved_at=row["retrieved_at"],issuer_inn=row.get("issuer_inn"),
            isin=row.get("isin"),currency="RUB",measurement_unit="million",metrics=metrics,
            review_status=status,extraction_method=row["extraction_method"],
            eligible_for_quality_ranking=eligible,ranking_excluded_reason=row.get("ranking_excluded_reason"),
            source_run_id=run_id,provenance={
                "source_commit":commit,"evidence_id":row["evidence_id"],
                "source_run_url":f"https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/{run_id}",
                "identity_evidence_url":row.get("identity_evidence_url"),
                "publication_evidence_url":row.get("publication_evidence_url"),
                "publication_date_metadata":row.get("publication_date_metadata"),
                "observed_available_at":row["observed_available_at"],
                "reviewed_pages":row.get("reviewed_pages"),"audit_note":row.get("audit_note"),
                "debt_definition":row.get("debt_definition"),"scope":"research_only",
                "import_method":"ledger_with_original_pdf_hash_validation",
            }))
    if not result or len(result)!=data["annual_records"]:
        raise ValueError("Evidence count mismatch")
    if any({x["reporting_year"] for x in result if x["instrument"]==ticker}!={2024,2025}
           for ticker in {x["instrument"] for x in result}):
        raise ValueError("Both annual periods required")
    return result


def import_rows(rows, *, session=None):
    base=os.environ.get("SUPABASE_URL","").rstrip("/")
    secret=os.environ.get("SUPABASE_SERVICE_ROLE_KEY","").strip()
    if base!=PROJECT_URL or not secret or secret.startswith("sb_publishable_"):
        raise ValueError("Research project server credentials not configured")
    headers={"apikey":secret,"Accept":"application/json","Content-Type":"application/json"}
    if not secret.startswith("sb_secret_"):
        headers["Authorization"]="Bearer "+secret
    client=session or requests.Session()
    url=base+"/rest/v1/"+TABLE
    # Insert-only with immutable source revision key; no updates/deletes.
    response=client.post(url,params={"on_conflict":",".join(KEY)},
        headers={**headers,"Prefer":"resolution=ignore-duplicates,return=minimal"},
        json=rows,timeout=35,allow_redirects=False)
    if response.status_code not in (200,201,204):
        raise RuntimeError(f"Evidence import HTTP {response.status_code}")
    # Re-read every key: duplicates must have the same immutable financial data.
    for row in rows:
        params={key:"eq."+str(row[key]) for key in KEY}
        params["select"]="metrics,source_url,review_status,reporting_basis,extraction_method,eligible_for_quality_ranking"
        response=client.get(url,params=params,headers=headers,timeout=20,allow_redirects=False)
        if response.status_code!=200:
            raise RuntimeError(f"Evidence readback HTTP {response.status_code}")
        result=response.json()
        fields=("metrics","source_url","review_status","reporting_basis","extraction_method","eligible_for_quality_ranking")
        if len(result)!=1 or any(result[0].get(k)!=row[k] for k in fields):
            raise RuntimeError("Stored source revision conflicts with reviewed ledger")
    return len(rows)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--root",default="issuer_pdf_evidence")
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    rows=load_payload(args.root,int(os.environ["GITHUB_RUN_ID"]),os.environ["GITHUB_SHA"])
    verified=import_rows(rows) if args.apply else 0
    print(json.dumps({"research_rows_validated":len(rows),"database_rows_confirmed":verified,
                      "issuers":sorted({r["instrument"] for r in rows}),
                      "production_portfolio_writes":False,"real_orders":False}))
if __name__=="__main__":
    main()
