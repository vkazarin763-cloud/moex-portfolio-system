"""Shared sector research engine, not a price target or a portfolio decision.

A sector configuration selects a mathematical primitive, not a new program.
Dated source evidence and hypothetical shocks are kept separate.
"""
import json
from collections import Counter
from datetime import datetime,timezone,date
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
from portfolio_engine.fundamentals.distribution_model import number
from portfolio_engine.fundamentals.shared_cashflow_research import residual_sensitivity,fmt

# Sector method choices are research requirements, not completed valuations.
TEMPLATES={
 "oil_gas":{"primitive":"cash_residual","inputs":["operating_cash_flow","cash_capex"],"drivers":["realized_commodity_prices","export_volume","taxes","fx","capex"],"valuation":"fcff_dcf","missing_for_valuation":["normalized_fcff","production_forecast","tax_regime","net_debt_bridge","wacc","share_rights"]},
 "gold_mining":{"primitive":"gold_sales","inputs":["gold_revenue","other_revenue","revenue"],"drivers":["realized_rub_gold_price","gold_sales_volume","unit_cost","reserves","capex"],"valuation":"finite_mine_life_dcf","missing_for_valuation":["realized_price_and_volume_bridge","mine_life_and_reserves","cash_cost_bridge","cashflow","sustaining_and_growth_capex","net_debt_bridge","wacc","share_rights"]},
 "metals":{"primitive":"margin","inputs":["revenue","ebitda"],"drivers":["metal_sales_mix","realized_prices","unit_cost","fx","capex"],"valuation":"fcff_dcf","missing_for_valuation":["metal_sales_volume_and_prices","normalized_fcff","net_debt_bridge","wacc","share_rights"]},
 "chemicals":{"primitive":"margin","inputs":["revenue","operating_profit"],"drivers":["fertilizer_prices","sales_volume","feedstock_cost","fx"],"valuation":"fcff_dcf","missing_for_valuation":["product_mix","feedstock_and_cost_bridge","normalized_fcff","net_debt_bridge","wacc","share_rights"]},
 "bank":{"primitive":"bank_ratios","inputs":["net_interest_margin","cost_of_risk","roe","capital_adequacy_N20_0"],"drivers":["interest_margin","credit_loss","capital_requirements","funding_cost"],"valuation":"residual_income_or_capital_distributions","missing_for_valuation":["average_interest_earning_assets","average_loan_exposure","attributable_equity","regulatory_capital_bridge","risk_weighted_assets","capital_requirements","cost_of_equity","share_rights"]},
 "retail":{"primitive":"margin","inputs":["revenue","adjusted_ebitda_pre_ifrs16"],"drivers":["same_store_sales","traffic","gross_margin","rent","capex"],"valuation":"lease_consistent_fcff_dcf","missing_for_valuation":["lease_consistent_cashflow","capex","net_debt_lease_bridge","wacc","share_rights"]},
 "telecom":{"primitive":"margin","inputs":["revenue","oibda"],"drivers":["subscriber_revenue","service_mix","opex","capex","refinancing"],"valuation":"segment_dcf_or_sotp","missing_for_valuation":["nonbank_segment_cashflow","bank_capital_and_value","capex_scope","net_debt_and_minorities_bridge","wacc","share_rights"]},
 "technology":{"primitive":"margin","inputs":["revenue","adjusted_ebitda"],"drivers":["segment_growth","margin","investment","dilution","financial_services"],"valuation":"segment_dcf_or_sotp","missing_for_valuation":["segment_cashflow","financial_services_capital","normalized_profit","net_debt_and_minorities_bridge","wacc","diluted_share_rights"]},
}
# Only known pilot businesses are routed explicitly; never infer a group from OKVED alone.
PILOT={"NVTK":"oil_gas","PLZL":"gold_mining","GMKN":"metals","PHOR":"chemicals","SBER":"bank","X5":"retail","MTSS":"telecom","YDEX":"technology"}
MONEY={"million RUB","billion RUB","million USD","billion USD"}
ROOT=Path("portfolio_engine")

def load(path):
    raw=Path(path).read_bytes(); d=json.loads(raw)
    if d.get("research_only") is not True or d.get("trading_enabled") is not False: raise ValueError("Nonresearch input")
    return d,sha256(raw).hexdigest()

def metric_map(rows):
    out={}
    for m in rows:
        k=m["metric"]
        if k in out: raise ValueError("Duplicate metric: "+k)
        out[k]=m
    return out

def same_flows(m,keys):
    a=[m[k] for k in keys]
    if len({v["unit"] for v in a})!=1 or a[0]["unit"] not in MONEY or any(v.get("as_of") for v in a):
        raise ValueError("Incompatible flow basis or unit")
    return [number(v["value"]) for v in a],a[0]["unit"]

def margin_model(m,keys):
    (revenue,profit),unit=same_flows(m,keys)
    if revenue<=0: raise ValueError("Nonpositive revenue")
    base_margin=profit/revenue
    scenarios=[]
    for name,sales,delta in (("adverse","-.05","-.01"),("reference","0","0"),("favorable",".05",".01")):
        r=revenue*(1+number(sales)); margin=base_margin+number(delta)
        scenarios.append({"scenario":name,"revenue":fmt(r),"margin_pct":fmt(margin*100),"operating_measure":fmt(r*margin),"revenue_shock_fraction":sales,"margin_delta_fraction":delta})
    return {"unit":unit,"metric":keys[1],"base_margin_pct":fmt(base_margin*100),"scenarios":scenarios,
        "interpretation":"Mechanical group-level revenue/margin shocks. Not a forecast, net income or cashflow. Issuer-specific adjusted measures are not comparable across groups."}

def gold_model(m,keys):
    (gold,other,total),unit=same_flows(m,keys)
    if gold<=0 or other<0 or gold+other!=total: raise ValueError("Revenue reconciliation")
    prior=[number(m[k]["prior"]) for k in keys]
    if prior[0]+prior[1]!=prior[2] or prior[2]<=0: raise ValueError("Prior revenue reconciliation")
    a,e,l=[m[k] for k in ("assets","equity","liabilities")]
    if any(v["unit"]!=unit or v.get("as_of")!=a.get("as_of") or v.get("prior_as_of")!=a.get("prior_as_of") for v in (a,e,l)): raise ValueError("Balance scope")
    av,ev,lv=[number(v["value"]) for v in (a,e,l)]
    ap,ep,lp=[number(v["prior"]) for v in (a,e,l)]
    if av<=0 or ap<=0 or av!=ev+lv or ap!=ep+lp: raise ValueError("Unbalanced disclosure")
    debt=[m[k] for k in ("long_term_loans","short_term_loans")]
    if any(v["unit"]!=unit or v.get("as_of")!=a.get("as_of") or v.get("prior_as_of")!=a.get("prior_as_of") for v in debt): raise ValueError("Debt scope")
    gross=sum(number(v["value"]) for v in debt)
    if gross<0: raise ValueError("Debt sign")
    scenarios=[]
    for name,price,volume in (("adverse","-.10","-.05"),("reference","0","0"),("favorable",".10",".05")):
        g=gold*(1+number(price))*(1+number(volume))
        scenarios.append({"scenario":name,"gold_revenue":fmt(g),"total_revenue":fmt(g+other),"realized_rub_price_shock":price,"sales_volume_shock":volume})
    return {"unit":unit,"gold_revenue_share_pct":fmt(gold/total*100),"revenue_yoy_pct":fmt((total/prior[2]-1)*100),
        "balance_equity_to_assets_pct":fmt(ev/av*100),"disclosed_loans_total":fmt(gross),"scenarios":scenarios,
        "interpretation":"Other revenue fixed. Realized RUB price and volume shocks; FX pass-through, cash costs, profits and cashflow are not inferred."}

def bank_model(m,keys):
    ratios={}
    for k in keys:
        v=m[k]
        if v["unit"]!="percent": raise ValueError("Bank ratio unit")
        x=number(v["value"]); p=v.get("prior")
        ratios[k]={"reported_pct":fmt(x),"prior_pct":fmt(number(p)) if p is not None else None,"change_pp":fmt(x-number(p)) if p is not None else None}
    return {"reported_ratios":ratios,"monetary_scenario":None,
        "interpretation":"Reported bank ratios, not industrial OCF-capex. NIM and cost-of-risk shocks need average earning assets and loan exposure with matching annualization and basis; capital capacity needs regulatory reconciliation."}

def evaluate(sector,rows):
    spec=TEMPLATES[sector]; m=metric_map(rows)
    keys=spec["inputs"]; missing=[k for k in keys if k not in m]
    if missing: return {"status":"insufficient_evidence","missing_inputs":missing,"result":None}
    kind=spec["primitive"]
    if kind=="margin": result=margin_model(m,keys)
    elif kind=="gold_sales": result=gold_model(m,keys)
    elif kind=="bank_ratios": result=bank_model(m,keys)
    elif kind=="cash_residual":
        (a,b),unit=same_flows(m,keys)
        result={"unit":unit,**residual_sensitivity(a,b),"interpretation":"Mechanical OCF less cash capex, not FCFE or forecast. Commodity-price impact withheld without realized price/volume and cost bridge."}
    else: raise ValueError("Unknown primitive")
    return {"status":"conditional_diagnostic_only" if kind=="bank_ratios" else "conditional_scenario_calculated","missing_inputs":[],"result":result}

def main():
    baseline,bh=load(ROOT/"data/research_baseline_2026_12_19.json")
    checkpoint,ch=load(ROOT/"data/public_research_checkpoint_2026_12_20.json")
    polyus,ph=load(ROOT/"fundamentals/polyus_rub_evidence_2026_12_20.json")
    extra,eh=load(ROOT/"fundamentals/priority_sector_evidence_2026_12_20.json")
    additional={p["ticker"]:p for p in extra["rows"]}
    profiles={p["ticker"]:p for p in baseline["profiles"]}
    groups={r["issuer_key"]:r["tickers"] for r in checkpoint["identity"]["issuer_groups"]}
    packet=checkpoint["packet"]["rows"]
    if not checkpoint["identity"]["directory_complete"] or len(groups)!=len(packet) or groups!={r["issuer_key"]:r["tickers"] for r in packet}: raise ValueError("Identity scope")
    if set(profiles)!=set(PILOT): raise ValueError("Pilot baseline scope")
    rows=[]
    for r in packet:
        known=[t for t in r["tickers"] if t in PILOT]
        row={"issuer_key":r["issuer_key"],"tickers":r["tickers"],"period_end":r["period_end"],"fair_value":None,"investment_signal":None,"portfolio_allocation":None}
        new=[t for t in r["tickers"] if t in additional]
        if not known and len(new)==1:
            t=new[0]; i=additional[t]; sector=i["sector"]
            if date.fromisoformat(i["period_end"])>datetime.now(timezone.utc).date(): raise ValueError("Future period")
            keys=["revenue","adjusted_ebitda" if t=="RUAL" else "oibda"]
            result=margin_model(metric_map(i["metrics"]),keys)
            row.update(ticker=t,sector=sector,period_end=i["period_end"],classification="primary_group_release_candidate",source_url=i["source_url"],source_status=extra["source_status"],source_ledger_sha256=eh,source_document_sha256=i["source_sha256"],accounting_basis=i["basis"],metrics_used=i["metrics"],model_method="margin",valuation_method=TEMPLATES[sector]["valuation"],valuation_requirements=TEMPLATES[sector]["missing_for_valuation"],valuation_status="withheld_missing_verified_inputs",status="conditional_scenario_calculated",result=result)
        elif len(known)!=1:
            row.update(status="group_sector_and_source_required",sector=None,next_research_action=r["next_research_action"])
        else:
            t=known[0]; p=profiles[t]; sector=PILOT[t]
            evidence=p["financial_evidence"]
            i=polyus if t=="PLZL" else evidence.get("interim") or evidence["integrated_dossier"]["annual_interim"]["interim"]
            if i["ticker"]!=t or i["period_end"]!=r["period_end"] or p["report_period_end"]!=r["period_end"] or date.fromisoformat(i["period_end"])>datetime.now(timezone.utc).date(): raise ValueError("Evidence scope")
            status=i.get("source_status") or i.get("status")
            row.update(ticker=t,sector=sector,classification="dated_pilot_business_mapping_not_mass_verified",
                source_url=i["source_url"],source_status=status,source_ledger_sha256=ph if t=="PLZL" else bh,
                source_locator="PDF pages 6-7 in Polyus ledger" if t=="PLZL" else "baseline profile interim metrics",
                accounting_basis=i.get("basis","issuer interim release; exact metric labels preserved"),
                metrics_used=[m for m in i["metrics"] if m["metric"] in TEMPLATES[sector]["inputs"] or t=="PLZL" and m["metric"] in ("assets","equity","liabilities","long_term_loans","short_term_loans")],
                model_method=TEMPLATES[sector]["primitive"],valuation_method=TEMPLATES[sector]["valuation"],
                valuation_requirements=TEMPLATES[sector]["missing_for_valuation"],drivers=TEMPLATES[sector]["drivers"],
                valuation_status="withheld_missing_verified_inputs",**evaluate(sector,i["metrics"]))
        rows.append(row)
    out={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),"source_sha256":{"baseline":bh,"checkpoint":ch,"polyus":ph,"priority":eh},
         "rows":rows,"templates":TEMPLATES,"counts":dict(Counter(r["status"] for r in rows)),
         "limitations":["Dated evidence, not live financial refresh. All scenarios are illustrative mechanical shocks, not calibrated forecasts.",
          "Unknown group sectors are not inferred from legal entity codes. Eight original pilot mappings and two additional primary-text candidates.",
          "No verified fair value, trading decision or portfolio allocation; source grades preserved; no AI calls."]}
    Path("sector_model_engine.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("SECTOR_ENGINE_COVERAGE",len(rows),json.dumps(out["counts"]),flush=True)
    for r in rows:
        if r.get("sector"): print("SECTOR_ENGINE_PILOT",r["ticker"],r["sector"],r["status"],json.dumps(r.get("result"),ensure_ascii=False),flush=True)
    if len(rows)!=217 or sum(bool(r.get("sector")) for r in rows)!=10 or any(r["status"]=="insufficient_evidence" for r in rows): raise SystemExit("Unexpected pilot coverage")
if __name__=="__main__": main()
