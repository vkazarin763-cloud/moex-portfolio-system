"""Conditional equity cash distribution valuation, not an actual FCFE forecast."""
import json
from datetime import datetime,date,timezone
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
from portfolio_engine.fundamentals.issuer_valuation_research import issued_value

def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only input")
    return d

def n(v):
    x=D(str(v))
    if not x.is_finite(): raise ValueError("Nonfinite input")
    return x

def fmt(v):
    return str(v.quantize(D(".01")))

def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    refresh=load("issuer_information_refresh.json")
    cash=load("issuer_cash_capacity_research.json")
    h=sha256(raw).hexdigest()
    if cash["source_sha256"]!=h or cash["observed_at"]!=refresh["observed_at"]:
        raise ValueError("Snapshot mismatch")
    path=Path(__file__).with_name("nvtk_conditional_equity_evidence_2026_12_20.json")
    e=load(path)
    a,i,c,r=e["annual"],e["interim"],e["capital"],e["rate"]
    now=datetime.now(timezone.utc)
    observed=datetime.fromisoformat(refresh["observed_at"])
    if date.fromisoformat(e["review_date"])>now.date(): raise ValueError("Future review")
    if e["ticker"]!="NVTK" or a["unit"]!=i["unit"] or a["unit"]!="million RUB" or (a["period_end"],i["period_end"],i["prior_period_end"])!=("2025-12-31","2026-06-30","2025-06-30"):
        raise ValueError("Cash scope mismatch")
    if not 0<=(observed.date()-date.fromisoformat(r["effective_date"])).days<=7:
        raise ValueError("Rate reference outside dated window")
    ocf=(n(a["ocf"])-n(i["prior_ocf"])+n(i["ocf"]))/1000
    capex=(n(a["capex"])-n(i["prior_capex"])+n(i["capex"]))/1000
    p=[p for p in cash["profiles"] if p["ticker"]=="NVTK"]
    if len(p)!=1: raise ValueError("Cash profile unavailable")
    saved=p[0]["dated_cash_or_policy_reference"]
    if n(saved["ttm_operating_cash_flow"])!=ocf or n(saved["ttm_cash_capex"])!=capex:
        raise ValueError("Cash bridge discrepancy")
    shares=n(c["issued_ordinary"])
    profiles=[p for p in refresh["profiles"] if p["ticker"]=="NVTK"]
    if len(profiles)!=1: raise ValueError("Issuer profile unavailable")
    value,classes,status=issued_value(profiles[0],observed)
    if value is None or len(classes)!=1 or n(classes[0]["issued_shares"])!=shares or classes[0]["isin"]!=c["isin"]:
        raise ValueError("Issued capital mismatch")
    rows=[]
    for s in e["scenarios"]:
        o=ocf*(1+n(s["ocf_change_pct"])/100)
        k=capex*(1+n(s["capex_change_pct"])/100)
        f=n(s["distributable_fraction_pct"])/100
        growth=n(s["annual_cash_growth_pct"])/100
        g=n(s["terminal_growth_pct"])/100
        discount=(n(r["yield_10y_pct"])+n(s["risk_premium_pp"]))/100
        if not (o>k>0 and 0<f<=1 and growth>-1 and 0<=g<discount<1):
            raise ValueError("Invalid cash assumptions")
        first=(o-k)*f
        flows=[first*(1+growth)**j for j in range(3)]
        pv_explicit=sum(v/(1+discount)**(j+1) for j,v in enumerate(flows))
        pv_terminal=flows[-1]*(1+g)/(discount-g)/(1+discount)**3
        total=pv_explicit+pv_terminal
        rows.append({"scenario":s,"discount_rate_pct":fmt(discount*100),
                     "first_period_ocf_billion_rub":fmt(o),"first_period_cash_capex_billion_rub":fmt(k),
                     "assumed_equity_distributions_billion_rub":[fmt(v) for v in flows],
                     "pv_explicit_billion_rub":fmt(pv_explicit),"pv_terminal_billion_rub":fmt(pv_terminal),
                     "terminal_share_pct":fmt(pv_terminal/total*100),
                     "conditional_equity_value_billion_rub":fmt(total),
                     "conditional_value_per_issued_share_rub":fmt(total*D(1000000000)/shares)})
    out={"research_only":True,"trading_enabled":False,"ticker":"NVTK","observed_at":refresh["observed_at"],
         "analysis_created_at":now.isoformat(),"source_sha256":h,"ledger_sha256":sha256(path.read_bytes()).hexdigest(),
         "cash_report_sha256":sha256(Path("issuer_cash_capacity_research.json").read_bytes()).hexdigest(),
         "source_evidence":e,"ttm_reference":{"period_end":i["period_end"],"ocf_billion_rub":str(ocf),"capex_billion_rub":str(capex),"residual_billion_rub":str(ocf-capex)},
         "market_reference":classes,"scenarios":rows,"status":"conditional_distribution_valuation_not_current_fair_value",
         "fair_value":None,"limitations":e["limitations"]}
    Path("nvtk_conditional_equity_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Novatek conditional equity distributions","TTM OCF less cash capex: "+str(ocf-capex)+" RUB bn (not FCFE).",
           "| Scenario | First period assumed distribution (RUB bn) | Conditional value per issued share (RUB) | Terminal share (%) |","|---|---:|---:|---:|"]
    for row in rows:
        lines.append("| "+" | ".join([row["scenario"]["id"],row["assumed_equity_distributions_billion_rub"][0],row["conditional_value_per_issued_share_rub"],row["terminal_share_pct"]])+" |")
    lines+=["","## Limitations"]+["- "+v for v in out["limitations"]]
    Path("nvtk_conditional_equity_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    for row in rows: print("NVTK_CONDITIONAL_VALUE",json.dumps(row))
    print("NVTK_CONDITIONAL_COVERAGE",len(rows),sum(len(r["assumed_equity_distributions_billion_rub"]) for r in rows),False)
if __name__=="__main__":
    main()
