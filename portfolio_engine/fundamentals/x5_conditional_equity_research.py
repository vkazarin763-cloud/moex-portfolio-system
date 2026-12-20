"""X5 conditional cash distributions using a consistent pre-IFRS16 scope."""
import json
from datetime import datetime,date,timezone
from decimal import Decimal as D
from pathlib import Path
from hashlib import sha256
from portfolio_engine.fundamentals.issuer_valuation_research import issued_value
from portfolio_engine.fundamentals.distribution_model import distribution_pv

def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only inputs")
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
    valuation=load("issuer_valuation_research.json")
    h=sha256(raw).hexdigest()
    if valuation["source_sha256"]!=h or valuation["observed_at"]!=refresh["observed_at"]:
        raise ValueError("Snapshot mismatch")
    path=Path(__file__).with_name("x5_conditional_equity_evidence_2026_12_20.json")
    e=load(path)
    a,g,r=e["actual"],e["guidance"],e["rate"]
    now=datetime.now(timezone.utc)
    observed=datetime.fromisoformat(refresh["observed_at"])
    if date.fromisoformat(e["review_date"])>now.date() or not 0<=(observed.date()-date.fromisoformat(r["effective_date"])).days<=7:
        raise ValueError("Source date mismatch")
    if e["ticker"]!="X5" or a["period_end"]!="2026-09-30" or a["unit"]!="million RUB" or g["period_end"]!="2026-12-31":
        raise ValueError("Accounting scope")
    if n(a["pre_ifrs16_ocf_before_wc"])+n(a["pre_ifrs16_wc_change"])-n(a["pre_ifrs16_net_interest_and_tax_cash_outflow"])!=n(a["pre_ifrs16_adjusted_ocf"]):
        raise ValueError("Cash bridge discrepancy")
    p=[p for p in refresh["profiles"] if p["ticker"]=="X5"]
    v=[p for p in valuation["profiles"] if p["ticker"]=="X5"]
    if len(p)!=1 or len(v)!=1: raise ValueError("Issuer profile missing")
    value,classes,status=issued_value(p[0],observed)
    if value is None or len(classes)!=1 or classes!=v[0]["classes"] or value!=n(v[0]["issued_value_rub"]):
        raise ValueError("Market reference mismatch")
    shares=n(classes[0]["issued_shares"])
    metrics=[m for m in v[0]["ratios"] if m["metric"]=="revenue" and m.get("denominator")]
    if len(metrics)!=1: raise ValueError("Missing revenue reference")
    d=metrics[0]["denominator"]
    if d["unit"]!="billion RUB" or d["period_end"]!=a["period_end"]:
        raise ValueError("Revenue scope")
    fy25=n(d["value"])*1000-n(a["revenue"])+n(a["prior_revenue"])
    if fy25<=0: raise ValueError("Invalid revenue reference")
    implied26=fy25*(1+n(g["revenue_growth_pct_approx"])/100)
    rows=[]
    for s in e["scenarios"]:
        rev=implied26*(1+n(s["growth_vs_guidance_implied_2026_pct"])/100)
        before_wc=rev*n(s["ocf_before_wc_margin_pct"])/100
        wc=rev*n(s["wc_contribution_pct"])/100
        interest_tax=rev*n(s["net_interest_tax_cash_outflow_pct"])/100
        capex=rev*n(s["capex_pct"])/100
        residual=before_wc+wc-interest_tax-capex
        discount=(n(r["yield_10y_pct"])+n(s["premium_pp"]))/100
        growth=n(s["terminal_growth_pct"])/100
        if not (rev>0 and before_wc>0 and interest_tax>0 and capex>0 and 0<=growth<discount<1):
            raise ValueError("Invalid assumptions")
        pv=None
        if residual>0:
            finite,terminal=distribution_pv([residual]*3,discount,growth)
            pv=finite+terminal
        rows.append({"scenario":s,"discount_rate_pct":fmt(discount*100),
                     "conditional_2027_revenue_billion_rub":fmt(rev/1000),
                     "conditional_ocf_before_wc_billion_rub":fmt(before_wc/1000),
                     "conditional_wc_contribution_billion_rub":fmt(wc/1000),
                     "conditional_net_interest_tax_cash_outflow_billion_rub":fmt(interest_tax/1000),
                     "conditional_capex_billion_rub":fmt(capex/1000),
                     "conditional_cash_residual_billion_rub":fmt(residual/1000),
                     "conditional_value_per_issued_share_rub":fmt(pv*D(1000000)/shares) if pv is not None else None,
                     "valuation_status":"hypothetical_full_positive_residual_distribution" if pv is not None else "withheld_negative_residual_financing_unmodeled"})
    out={"research_only":True,"trading_enabled":False,"ticker":"X5","observed_at":refresh["observed_at"],
         "analysis_created_at":now.isoformat(),"source_sha256":h,"ledger_sha256":sha256(path.read_bytes()).hexdigest(),
         "source_evidence":e,"market_reference":classes,
         "saved_fy2025_revenue_reference_billion_rub":fmt(fy25/1000),
         "guidance_implied_fy2026_revenue_billion_rub":fmt(implied26/1000),
         "source_quality":"FY2025 bridge saved; FY2026 interim PDF text independently retrieved; visual check pending",
         "scenarios":rows,"status":"conditional_distribution_valuation_not_current_fair_value","fair_value":None,"limitations":e["limitations"]}
    Path("x5_conditional_equity_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# X5 conditional pre-IFRS16 cash distribution scenarios","FY2026 guidance-implied revenue: "+out["guidance_implied_fy2026_revenue_billion_rub"]+" RUB bn (not actual).",
           "| Scenario | 2027 revenue (RUB bn) | Cash residual (RUB bn) | Conditional RUB per issued share |","|---|---:|---:|---:|"]
    for row in rows:
        lines.append("| "+" | ".join([row["scenario"]["id"],row["conditional_2027_revenue_billion_rub"],row["conditional_cash_residual_billion_rub"],str(row["conditional_value_per_issued_share_rub"]) if row["conditional_value_per_issued_share_rub"] is not None else "withheld"])+" |")
    lines+=["","## Limitations"]+["- "+v for v in out["limitations"]]
    Path("x5_conditional_equity_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    for row in rows: print("X5_CONDITIONAL_VALUE",json.dumps(row))
    print("X5_CONDITIONAL_COVERAGE",len(rows),sum(r["conditional_value_per_issued_share_rub"] is not None for r in rows),False)
if __name__=="__main__":
    main()
