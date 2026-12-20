"""Same-document cash flow diagnostics; no valuation promotion."""
import json
from collections import defaultdict
from pathlib import Path
from decimal import Decimal
from portfolio_engine.fundamentals.integrated_issuer_research import load
from portfolio_engine.fundamentals.cashflow_quality import assess, selftest

FIELDS = ("issuer_key","ticker","period_start","period_end","currency","accounting_basis","source_sha256","source_url")
METRICS = {"operating_cash_flow":"cfo","cash_ppe_intangible_purchases_signed":"purchases_signed","reported_capex":"reported_capex"}

def main():
    selftest()
    data,h=load("normalized_financial_candidates.json")
    groups=defaultdict(dict)
    for r in data["rows"]:
        if r["promotion_allowed"] is not False:
            raise ValueError("Unexpected promotion")
        if r["status"]!="normalized_candidate_unverified" or r["scope_status"]!="explicit_consolidated_ifrs_text" or not r.get("accounting_basis"):
            continue
        if r["metric"] not in METRICS:
            continue
        k=tuple(r.get(x) for x in FIELDS)
        if any(x is None or x=="" for x in k):
            continue
        m=METRICS[r["metric"]]
        v=Decimal(r["value_in_currency_units"])
        if not v.is_finite():
            raise ValueError("Nonfinite")
        g=groups[k]
        if m in g and g[m]!=v:
            raise ValueError("Conflicting values")
        g[m]=v
    rows=[]
    for k,g in groups.items():
        row=dict(zip(FIELDS,k))
        row["reporting_currency"]=row["currency"]
        row["cfo"]=str(g["cfo"]) if "cfo" in g else None
        signed=g.get("purchases_signed")
        row["capex"]=str(-signed) if signed is not None and signed<=0 else None
        row["fcf"]=None
        result=assess(row)
        residual=None
        if row["cfo"] is not None and row["capex"] is not None:
            residual=str(Decimal(row["cfo"])-Decimal(row["capex"]))
        rows.append({**row,"quality":result,"cash_purchases_residual":residual,
                     "reported_capex":str(g["reported_capex"]) if "reported_capex" in g else None,
                     "status":"research_candidate_only","promotion_allowed":False})
    out={"research_only":True,"trading_enabled":False,"promotion_allowed":False,"source_sha256":h,"rows":rows}
    Path("normalized_cashflow_quality.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("CASHFLOW_QUALITY",json.dumps({"groups":len(rows),"residuals":sum(r["cash_purchases_residual"] is not None for r in rows),"promoted":0}),flush=True)
if __name__=="__main__":
    main()
