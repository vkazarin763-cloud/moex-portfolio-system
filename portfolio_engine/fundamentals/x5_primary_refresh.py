"""X5 primary PDF byte recheck and scoped preliminary cash bridge.
No promotion of text-only evidence to visually verified figures.
"""
from pathlib import Path
from hashlib import sha256
from datetime import datetime,timezone
import json
import requests
from portfolio_engine.fundamentals.shared_cashflow_research import cash_pair,fmt
from portfolio_engine.fundamentals.distribution_model import number

URL="https://www.x5.ru/wp-content/uploads/2026/10/x5_q3_2026_financial_results_rus.pdf"
EXPECTED="6e1e78c616291d7090fae77c3ce176662d87cfa7674a96d7f58d81415c203a09"

def build():
    raw=Path(__file__).with_name("x5_conditional_equity_evidence_2026_12_20.json").read_bytes()
    ledger=json.loads(raw); a=ledger["actual"]
    out={"research_only":True,"trading_enabled":False,"ticker":"X5","source_url":URL,
         "checked_at":datetime.now(timezone.utc).isoformat(),"ledger_sha256":sha256(raw).hexdigest(),
         "status":"unavailable","model":None,"new_reporting_period":False,"financial_inputs_changed":False}
    try:
        if (ledger["research_only"],ledger["trading_enabled"],ledger["ticker"],a["url"],a["period_end"],a["unit"])!=(True,False,"X5",URL,"2026-09-30","million RUB"):
            raise ValueError("Scope mismatch")
        with requests.get(URL,timeout=(8,20),stream=True,allow_redirects=False) as response:
            if response.status_code!=200: raise RuntimeError("Source unavailable")
            chunks=[]; total=0
            for chunk in response.iter_content(65536):
                total+=len(chunk)
                if total>25_000_000: raise ValueError("PDF size limit")
                chunks.append(chunk)
        pdf=b"".join(chunks)
        if not pdf.startswith(b"%PDF-"): raise ValueError("Not PDF")
        out["observed_source_sha256"]=sha256(pdf).hexdigest()
        if out["observed_source_sha256"]!=EXPECTED:
            out["status"]="changed_document_requires_review"
            return out
        c,d=cash_pair(a["pre_ifrs16_adjusted_ocf"],a["pre_ifrs16_adjusted_investment_outflow"])
        p,q=cash_pair(a["prior_pre_ifrs16_adjusted_ocf"],a["prior_pre_ifrs16_adjusted_investment_outflow"])
        if number(a["pre_ifrs16_ocf_before_wc"])+number(a["pre_ifrs16_wc_change"])-number(a["pre_ifrs16_net_interest_and_tax_cash_outflow"])!=c:
            raise ValueError("Operating bridge mismatch")
        out["model"]={"period_end":a["period_end"],"unit":a["unit"],"current_residual":fmt(c-d),
          "prior_residual":fmt(p-q),"change":fmt(c-d-p+q),
          "ifrs16_separate_current_residual":fmt(number(a["ifrs16_adjusted_ocf"])-number(a["ifrs16_adjusted_investment_outflow"])),
          "cash_definition":"pre-IFRS16 adjusted OCF less adjusted investment outflow, not capex",
          "visual_review_pending":True,"fresh_row_extraction":False,"fair_value":None,"distributable_cash":None}
        out["status"]="unchanged_pdf_bytes_preliminary_ledger_recalculated"
    except Exception as e:
        out["error_type"]=type(e).__name__
    return out

if __name__=="__main__":
    result=build()
    Path("x5_primary_refresh.json").write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print("X5_PRIMARY_REFRESH",json.dumps(result,ensure_ascii=False),flush=True)
    if not result["model"]: raise SystemExit("X5 source not reverified")
