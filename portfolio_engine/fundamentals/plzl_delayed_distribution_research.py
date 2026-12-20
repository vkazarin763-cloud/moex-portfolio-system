"""Finite delayed distribution scenarios for Polyus; not a mine NAV or fair value."""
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
    valuation=load("issuer_valuation_research.json")
    h=sha256(raw).hexdigest()
    if valuation["source_sha256"]!=h or valuation["observed_at"]!=refresh["observed_at"]:
        raise ValueError("Snapshot mismatch")
    path=Path(__file__).with_name("plzl_delayed_distribution_evidence_2026_12_20.json")
    e=load(path)
    rate_path=Path(__file__).with_name("ydex_valuation_reference_2026_12_20.json")
    rate=load(rate_path)["rates"]
    observed=datetime.fromisoformat(refresh["observed_at"])
    now=datetime.now(timezone.utc)
    if date.fromisoformat(e["review_date"])>now.date(): raise ValueError("Future review")
    if not 0<=(observed.date()-date.fromisoformat(rate["effective_date"])).days<=7:
        raise ValueError("Stale rate reference")
    release=e["release"]; guidance=e["guidance_2026"]; a=e["assumptions"]
    if e["ticker"]!="PLZL" or release["period_end"]!="2026-06-30":
        raise ValueError("Issuer scope")
    ps=[p for p in refresh["profiles"] if p["ticker"]=="PLZL"]
    vs=[p for p in valuation["profiles"] if p["ticker"]=="PLZL"]
    if len(ps)!=1 or len(vs)!=1: raise ValueError("Missing issuer")
    value,classes,status=issued_value(ps[0],observed)
    if value is None or len(classes)!=1 or classes!=vs[0]["classes"] or value!=n(vs[0]["issued_value_rub"]):
        raise ValueError("Market reference mismatch")
    shares=n(classes[0]["issued_shares"])
    start,first,last=(a[k] for k in ("normalized_start_year","first_hypothetical_distribution_year","last_hypothetical_distribution_year"))
    if (start,first,last)!=(2027,2030,2043) or n(a["terminal_value_rub"])!=0 or n(a["nominal_annual_growth_pct"])!=0:
        raise ValueError("Unexpected finite horizon")
    if e["dividend"]["resumption_guaranteed"] is not False: raise ValueError("Invalid dividend assumption")
    rows=[]
    for s in a["scenarios"]:
        sales,price,tcc,fx,capex,f,premium=(n(s[k]) for k in ("sales_million_oz","gold_usd_oz","tcc_usd_oz","usd_rub","capex_million_usd","hypothetical_distribution_fraction_pct","premium_pp"))
        matched=[g for g in guidance["conditional_tcc"] if n(g["gold_usd_oz"])==price and n(g["usd_rub"])==fx]
        if len(matched)!=1 or not n(matched[0]["range"][0])<=tcc<=n(matched[0]["range"][1]):
            raise ValueError("TCC outside matched guidance reference")
        if not n(guidance["capex_million_usd"][0])<=capex<=n(guidance["capex_million_usd"][1]):
            raise ValueError("CAPEX outside reference range")
        r=(n(rate["zero_coupon_yields"]["10"])+premium)/100
        if not (sales>0 and price>tcc>0 and fx>0 and 0<f<=100 and 0<r<1):
            raise ValueError("Invalid assumptions")
        # USD million; nominal RUB billion. Neither residual nor assumed fraction is FCFE.
        revenue=sales*price
        cost=sales*tcc
        residual=(revenue-cost-capex)*fx/1000
        if residual<=0: raise ValueError("No positive residual in scenario")
        distribution=residual*f/100
        annuity=sum((1+r)**(-(y-start+1)) for y in range(first,last+1))
        pv=distribution*annuity
        required=(value/D(1000000000))/annuity
        rows.append({"scenario":s,"discount_rate_pct":fmt(r*100),
                     "gold_sales_revenue_million_usd":fmt(revenue),
                     "tcc_million_usd":fmt(cost),
                     "revenue_less_tcc_capex_billion_rub":fmt(residual),
                     "assumed_annual_distribution_billion_rub":fmt(distribution),
                     "first_distribution_year":first,"last_distribution_year":last,
                     "conditional_pv_billion_rub":fmt(pv),
                     "conditional_value_per_issued_share_rub":fmt(pv*D(1000000000)/shares),
                     "required_flat_annual_distribution_to_match_issued_value_billion_rub":fmt(required)})
    if len(rows)!=3 or len({r["scenario"]["id"] for r in rows})!=3: raise ValueError("Scenario coverage")
    out={"research_only":True,"trading_enabled":False,"ticker":"PLZL","observed_at":refresh["observed_at"],
         "analysis_created_at":now.isoformat(),"source_sha256":h,"ledger_sha256":sha256(path.read_bytes()).hexdigest(),
         "rate_ledger_sha256":sha256(rate_path.read_bytes()).hexdigest(),"source_evidence":e,"rate_reference":rate,
         "market_reference":classes,"scenarios":rows,"status":"hypothetical_finite_distribution_value_not_fair_value",
         "fair_value":None,"limitations":e["limitations"]}
    Path("plzl_delayed_distribution_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Polyus hypothetical delayed distributions","No distributions assumed in 2027–2029; modeled 2030–2043 only, zero terminal value.",
           "| Scenario | Residual RUB bn (not FCF) | Assumed annual distribution RUB bn | Conditional RUB per issued share |","|---|---:|---:|---:|"]
    for row in rows:
        lines.append("| "+" | ".join([row["scenario"]["id"],row["revenue_less_tcc_capex_billion_rub"],row["assumed_annual_distribution_billion_rub"],row["conditional_value_per_issued_share_rub"]])+" |")
    lines+=["","## Limitations"]+["- "+v for v in out["limitations"]]
    Path("plzl_delayed_distribution_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    for row in rows: print("PLZL_DELAYED_DISTRIBUTION",json.dumps(row))
    print("PLZL_DELAYED_COVERAGE",len(rows),first,last,False)
if __name__=="__main__":
    main()
