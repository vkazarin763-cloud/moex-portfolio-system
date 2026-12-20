"""PhosAgro FY2025 cash bridge and conditional distribution sensitivity; research only."""
import json
from datetime import datetime,date,timezone
from decimal import Decimal as D
from pathlib import Path
from hashlib import sha256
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
    path=Path(__file__).with_name("phor_conditional_equity_evidence_2026_12_20.json")
    e=load(path)
    rate_path=Path(__file__).with_name("ydex_valuation_reference_2026_12_20.json")
    rates=load(rate_path)["rates"]
    observed=datetime.fromisoformat(refresh["observed_at"])
    now=datetime.now(timezone.utc)
    if date.fromisoformat(e["review_date"])>now.date(): raise ValueError("Future review")
    if not 0<=(observed.date()-date.fromisoformat(rates["effective_date"])).days<=7:
        raise ValueError("Stale rate reference")
    a=e["annual"]; dividend=e["dividend"]; assumptions=e["assumptions"]
    if e["ticker"]!="PHOR" or a["period_end"]!="2025-12-31" or a["unit"]!="million RUB":
        raise ValueError("Source scope mismatch")
    if n(a["fertilizer_product_revenue"])+n(a["other_revenue"])!=n(a["revenue"]):
        raise ValueError("Revenue subtotal")
    if n(a["sulfur_and_sulfuric_acid"])+n(a["other_raw_materials"])!=n(a["raw_materials"]):
        raise ValueError("Raw costs subtotal")
    if not date.fromisoformat(dividend["record_date"])<observed.date() or dividend["cash_payment_verified"] is not False:
        raise ValueError("Dividend timing mismatch")
    ps=[p for p in refresh["profiles"] if p["ticker"]=="PHOR"]
    vs=[p for p in valuation["profiles"] if p["ticker"]=="PHOR"]
    if len(ps)!=1 or len(vs)!=1: raise ValueError("Missing issuer")
    value,classes,status=issued_value(ps[0],observed)
    if value is None or len(classes)!=1 or classes!=vs[0]["classes"] or value!=n(vs[0]["issued_value_rub"]):
        raise ValueError("Market reference mismatch")
    shares=n(classes[0]["issued_shares"])
    frac=n(assumptions["hypothetical_after_tax_cash_pass_through_pct"])/100
    if not 0<frac<=1: raise ValueError("Invalid pass through")
    rows=[]
    for s in assumptions["scenarios"]:
        rev_delta=n(a["fertilizer_product_revenue"])*n(s["fertilizer_revenue_change_pct"])/100
        sulfur_delta=n(a["sulfur_and_sulfuric_acid"])*n(s["sulfur_cost_change_pct"])/100
        raw_delta=n(a["other_raw_materials"])*n(s["other_raw_cost_change_pct"])/100
        ebitda_delta=rev_delta-sulfur_delta-raw_delta
        modeled=n(a["issuer_fcf"])+frac*ebitda_delta-n(s["additional_cash_capex_million_rub"])-n(s["other_incremental_cash_drain_million_rub"])
        r=(n(rates["zero_coupon_yields"]["10"])+n(s["premium_pp"]))/100
        g=n(s["terminal_growth_pct"])/100
        if not 0<=g<r<1: raise ValueError("Invalid discount assumptions")
        # No negative dividend, and no zero valuation inference from a cash deficit.
        pv=None
        if modeled>0:
            pv=sum(modeled/(1+r)**j for j in (1,2,3))+modeled*(1+g)/(r-g)/(1+r)**3
        rows.append({"scenario":s,"discount_rate_pct":fmt(r*100),
                     "revenue_delta_billion_rub":fmt(rev_delta/1000),
                     "raw_cost_delta_billion_rub":fmt((sulfur_delta+raw_delta)/1000),
                     "conditional_adjusted_ebitda_billion_rub":fmt((n(a["adjusted_ebitda"])+ebitda_delta)/1000),
                     "conditional_cash_residual_billion_rub":fmt(modeled/1000),
                     "conditional_value_per_issued_share_rub":fmt(pv*D(1000000)/shares) if pv is not None else None,
                     "valuation_status":"hypothetical_full_positive_residual_distribution" if pv is not None else "withheld_negative_residual_financing_unmodeled"})
    if len(rows)!=3 or len({r["scenario"]["id"] for r in rows})!=3: raise ValueError("Scenario coverage")
    out={"research_only":True,"trading_enabled":False,"ticker":"PHOR","observed_at":refresh["observed_at"],
         "analysis_created_at":now.isoformat(),"source_sha256":h,"ledger_sha256":sha256(path.read_bytes()).hexdigest(),
         "rate_ledger_sha256":sha256(rate_path.read_bytes()).hexdigest(),"source_evidence":e,"rate_reference":rates,
         "market_reference":classes,"scenarios":rows,"fair_value":None,
         "status":"conditional_fy2025_cash_sensitivity_not_current_fair_value","limitations":e["limitations"]}
    Path("phor_conditional_equity_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# PhosAgro conditional cash sensitivity","FY2025 reference, not current normalized FCF.",
           "| Scenario | EBITDA (RUB bn) | Cash residual (RUB bn) | Conditional RUB per issued share |","|---|---:|---:|---:|"]
    for row in rows:
        lines.append("| "+" | ".join([row["scenario"]["id"],row["conditional_adjusted_ebitda_billion_rub"],row["conditional_cash_residual_billion_rub"],str(row["conditional_value_per_issued_share_rub"]) if row["conditional_value_per_issued_share_rub"] is not None else "withheld"])+" |")
    lines+=["","## Limitations"]+["- "+v for v in out["limitations"]]
    Path("phor_conditional_equity_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    for row in rows: print("PHOR_CONDITIONAL_VALUE",json.dumps(row))
    print("PHOR_CONDITIONAL_COVERAGE",len(rows),sum(r["conditional_value_per_issued_share_rub"] is not None for r in rows),False)
if __name__=="__main__":
    main()
