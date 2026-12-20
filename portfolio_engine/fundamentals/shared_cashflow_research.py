"""Shared cash residual and sensitivity model. Not FCFE, fair value or orders."""
import json
from decimal import Decimal as D
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
from portfolio_engine.fundamentals.distribution_model import number

def cash_pair(ocf,outflow):
    a,b=number(ocf),number(outflow)
    if b<0: raise ValueError("Outflow must be a positive magnitude")
    return a,b

def ttm(annual,current,prior):
    a,c,p=map(lambda x:cash_pair(*x),(annual,current,prior))
    return cash_pair(a[0]+c[0]-p[0],a[1]+c[1]-p[1])

def fmt(x): return str(x.quantize(D("0.01")))

def residual_sensitivity(ocf,outflow):
    a,b=cash_pair(ocf,outflow)
    rows=[]
    # Mechanical shocks, not predicted events or fitted parameters.
    for name,shock,spend in (("reference",0,0),("ocf_down_10pct",-.1,0),
                            ("outflow_up_10pct",0,.1),("combined_stress",-.1,.1)):
        x=a+abs(a)*number(shock); y=b*(1+number(spend))
        rows.append({"scenario":name,"ocf":fmt(x),"outflow":fmt(y),"residual":fmt(x-y)})
    return {"ocf":fmt(a),"outflow":fmt(b),"residual":fmt(a-b),
            "coverage_ratio":fmt(a/b) if b>0 else None,
            "ocf_decline_to_break_even_pct":fmt((a-b)/a*100) if a>0 and a>=b else None,
            "ocf_increase_to_break_even_pct":fmt((b-a)/a*100) if a>0 and a<b else None,
            "scenarios":rows}

def read(name):
    raw=Path(__file__).with_name(name).read_bytes(); d=json.loads(raw)
    if d.get("research_only") is not True or d.get("trading_enabled") is not False: raise ValueError("Nonresearch input")
    return d,sha256(raw).hexdigest()

def main():
    n,nh=read("issuer_cash_capacity_evidence_2026_12_20.json")
    y,yh=read("ydex_cashflow_evidence_2026_12_20.json")
    x,xh=read("x5_conditional_equity_evidence_2026_12_20.json")
    p,ph=read("phor_conditional_equity_evidence_2026_12_20.json")
    rows=[]
    def add(t,period,unit,basis,current,prior,quality,urls,h,allow_sensitivity=True):
        a,b=cash_pair(*current); c,d=cash_pair(*prior)
        r={"ticker":t,"period_end":period,"unit":unit,"cash_definition":basis,"source_status":quality,
          "source_urls":urls,"ledger_sha256":h,"current_residual":fmt(a-b),"prior_comparison_residual":fmt(c-d),
          "change":fmt((a-b)-(c-d)),"fair_value":None,"distributable_cash":None,
          "sensitivity":residual_sensitivity(a,b) if allow_sensitivity else None}
        rows.append(r); print("SHARED_CASH_ROW",json.dumps(r,ensure_ascii=False),flush=True)
        return r
    a,i=n["NVTK"]["annual"],n["NVTK"]["interim"]
    if n["NVTK"]["unit"]!="million RUB" or (a["period_end"],i["period_end"],i["prior_period_end"])!=("2025-12-31","2026-06-30","2025-06-30"): raise ValueError("NVTK period/unit mismatch")
    cur=(i["operating_cash_flow"],i["cash_capex"]); prev=(i["prior_operating_cash_flow"],i["prior_cash_capex"])
    r=add("NVTK",i["period_end"],"million RUB","consolidated OCF less cash capex",cur,prev,n["source_quality"],[i["source_url"],a["source_url"]],nh)
    r["ttm_sensitivity"]=residual_sensitivity(*ttm((a["operating_cash_flow"],a["cash_capex"]),cur,prev))
    print("SHARED_CASH_TTM","NVTK",json.dumps(r["ttm_sensitivity"]),flush=True)
    if (y["ticker"],y["unit"],y["period_start"],y["period_end"],y["comparison_period_end"])!=("YDEX","billion RUB","2026-01-01","2026-09-30","2025-09-30"): raise ValueError("YDEX scope mismatch")
    c,d=y["cashflow"]["current"],y["cashflow"]["prior"]
    r=add("YDEX",y["period_end"],y["unit"],"consolidated OCF less PPE/intangible purchases",(c["ocf"],c["ppe_intangible_purchase"]),(d["ocf"],d["ppe_intangible_purchase"]),y["source_status"],[y["source_url"]],yh)
    # Sensitivity only, not a reconstruction of standalone fintech cash flow.
    r["two_financial_services_lines_removed_residual"]=fmt(number(c["ocf"])-number(c["customer_loans_change"])-number(c["customer_deposits_and_other_financial_liabilities_change"])-number(c["ppe_intangible_purchase"]))
    r["lease_principal_after_residual"]=fmt(number(c["ocf"])-number(c["ppe_intangible_purchase"])-number(c["lease_principal_paid"]))
    print("SHARED_CASH_SCOPE","YDEX",r["two_financial_services_lines_removed_residual"],r["lease_principal_after_residual"],flush=True)
    a=x["actual"]
    if (x["ticker"],a["period_end"],a["unit"])!=("X5","2026-09-30","million RUB"): raise ValueError("X5 scope mismatch")
    add("X5",a["period_end"],a["unit"],"pre-IFRS16 adjusted OCF less adjusted investment outflow, not capex",(a["pre_ifrs16_adjusted_ocf"],a["pre_ifrs16_adjusted_investment_outflow"]),(a["prior_pre_ifrs16_adjusted_ocf"],a["prior_pre_ifrs16_adjusted_investment_outflow"]),a["status"],[a["url"]],xh,False)
    # Separate accounting basis and period; never substitute for the 9M adjusted series.
    raw=Path(__file__).with_name("x5_consolidated_cashflow_2026_06_30.json").read_bytes()
    q=json.loads(raw)
    if (q["ticker"],q["basis"],q["unit"],q["eligible_for_valuation"])!=("X5","consolidated IFRS including IFRS16","million RUB",False): raise ValueError("X5 consolidated scope mismatch")
    if q["fields"]!=["operating_cash_flow","ppe_and_initial_direct_rou_costs","intangible_purchases","lease_principal"]: raise ValueError("X5 fields mismatch")
    def x5_pair(k):
        a,b,c,d=map(number,q["rows"][k])
        if min(b,c,d)<0: raise ValueError("X5 outflow sign")
        if a-b-c-d!=number(q["residual"][k]): raise ValueError("X5 residual mismatch")
        return cash_pair(a,b+c+d)
    cur,prev,annual=map(x5_pair,("H12026","H12025","FY2025"))
    bridge=ttm(annual,cur,prev)
    if bridge[0]-bridge[1]!=number(q["residual"]["TTM"]): raise ValueError("X5 TTM mismatch")
    r=add("X5","2026-06-30",q["unit"],"IFRS16 OCF less PPE including initial direct ROU costs, intangibles and lease principal",cur,prev,q["status"],[v["url"] for v in q["sources"].values()],sha256(raw).hexdigest(),False)
    r["ttm_residual"]=fmt(bridge[0]-bridge[1])
    r["ttm_mechanical_sensitivity"]=residual_sensitivity(*bridge)
    r["scope_limitations"]=q["limitations"]
    r["eligible_for_valuation"]=False
    print("SHARED_CASH_TTM","X5",json.dumps(r["ttm_mechanical_sensitivity"]),flush=True)
    f,fh=read("x5_financing_bridge_2026_06_30.json")
    debt,dh=read("x5_debt_research_2026_06_30.json")
    val,vh=read("x5_normalized_cash_valuation_research.json")
    for ledger in (f,debt,val):
        if ledger["ticker"]!="X5" or ledger["eligible_for_valuation"] is not False: raise ValueError("X5 research gate")
    for k in ("H12025","FY2025","H12026","TTM"):
        o,i,pay_in,pay_out,b,rep,lease,other,nci,div,buy,sale,fx,change=map(number,f["rows"][k])
        broad=o+i+b-rep-lease-other
        if broad-nci-div-buy+sale+fx!=change: raise ValueError("X5 cash bridge mismatch")
        if k=="TTM":
            normalized=broad-pay_in+pay_out-b+rep
    if normalized!=number(val["base_cash_million_rub"]) or normalized!=number(debt["normalized_cash_reference"]): raise ValueError("X5 normalized cash mismatch")
    d=debt["current"]
    if number(d["short"])+number(d["long"])!=number(d["total"]): raise ValueError("X5 debt mismatch")
    scenarios=[]
    for s in val["rows"]:
        rate,g=number(s["r"]),number(s["g"])
        if rate<=g or number(val["share_count_proxy"])<=0: raise ValueError("X5 capitalization assumptions")
        value=number(s["cash"])*D(100000000)/(rate-g)/number(val["share_count_proxy"])
        if abs(value-number(s["conditional_rub_per_share"]))>D("0.01"): raise ValueError("X5 conditional value mismatch")
        scenarios.append({"id":s["id"],"conditional_rub_per_share":fmt(value),"cash_million_rub":s["cash"],"discount_pct":s["r"],"growth_pct":s["g"]})
    r["normalized_cash_research"]={"cash_million_rub":fmt(normalized),"debt_as_of":d["date"],"refinancing_sensitivity":debt["rows"],"conditional_capitalization":scenarios,"ledger_hashes":[fh,dh,vh],"limitations":f["limitations"]+debt["limitations"]+val["limitations"],"eligible_for_valuation":False,"fair_value":None}
    print("X5_NORMALIZED_RESEARCH",json.dumps(r["normalized_cash_research"],ensure_ascii=False),flush=True)
    a=p["interim"]
    if p["ticker"]!="PHOR" or a["period_end"]!="2026-09-30": raise ValueError("PHOR scope mismatch")
    add("PHOR",a["period_end"],"million RUB","OCF less purchases of PPE and intangibles; column review pending",(a["ocf_million_rub"],a["capex_million_rub"]),(a["prior_ocf_million_rub"],a["prior_capex_million_rub"]),a["status"],[a["url"]],ph,False)
    m,mh=read("mts_cashflow_evidence_2026_12_20.json")
    if (m["ticker"],m["period_end"],m["prior_period_end"],m["unit"])!=("MTSS","2026-09-30","2025-09-30","million RUB"): raise ValueError("MTS scope mismatch")
    v=m["metrics"]
    def mts_pair(k):
        a,b=number(v["ppe"][k]),number(v["intangibles_ex_4g"][k])
        if a>0 or b>0: raise ValueError("Unexpected MTS purchase sign")
        return cash_pair(v["ocf"][k],-a-b)
    cur,prev=mts_pair("current"),mts_pair("prior")
    r=add("MTSS",m["period_end"],m["unit"],"consolidated OCF less PPE and intangible purchases excluding 4G licenses",cur,prev,m["source_status"],[m["source_url"]],mh)
    if number(v["lease_principal"]["current"])>0: raise ValueError("Unexpected lease sign")
    r["lease_principal_after_residual"]=fmt(cur[0]-cur[1]+number(v["lease_principal"]["current"]))
    r["single_bank_loan_line_removed_residual"]=fmt(cur[0]-cur[1]-number(v["bank_loans_change"]["current"]))
    r["scope_limitations"]=m["limitations"]
    print("SHARED_CASH_SCOPE","MTSS",r["single_bank_loan_line_removed_residual"],r["lease_principal_after_residual"],flush=True)
    # Keep fundamentally different models separate.
    for t,reason in (("SBER","bank capital and distributions, not industrial OCF-capex"),("PLZL","comparable OCF inputs unavailable in selected ledger"),("GMKN","issuer FCF definitions not reconciled to OCF and capex")):
        rows.append({"ticker":t,"status":"withheld","reason":reason,"fair_value":None,"distributable_cash":None})
    out={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),"rows":rows,
      "limitations":["Mechanical cash residuals, not comparable cross-issuer rankings or FCFE. No annualization of interim figures.",
      "X5 consolidated TTM mechanical sensitivity is provisional; X5 pre-IFRS16 and PHOR remain arithmetic only.",
      "Different currencies, periods and accounting definitions must remain distinct. All ledgers are dated prior research, not new source retrieval."]}
    Path("shared_cashflow_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("SHARED_CASH_COVERAGE",len(rows),sum("current_residual" in r for r in rows),sum(bool(r.get("sensitivity")) for r in rows),flush=True)
if __name__=="__main__": main()
