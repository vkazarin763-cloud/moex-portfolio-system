"""Common valuation horizon contract; offline conditional model research only.

A one-year continuation is the roll-forward of an EXISTING hypothetical
cash distribution valuation, not a target price or independent forecast.
Issuer-specific scenarios must never be treated as a shared market shock.
No selection, sizing, ranking, broker access or order output.
"""
from collections import Counter
from decimal import Decimal as D
from datetime import date
from pathlib import Path
import json
from portfolio_engine.fundamentals.integrated_issuer_research import load,index

BN=D(10)**9
def num(x):
    if isinstance(x,bool) or x is None: raise ValueError("Missing or invalid number")
    v=D(str(x))
    if not v.is_finite(): raise ValueError("Nonfinite number")
    return v

def rounded(x):
    return str(x.quantize(D(".01")))

def continuation(value,distribution,discount):
    """Assume end-of-year distribution, unchanged conditional future stream.
    V0 = (D1 + V1)/(1+r). This identity is not evidence of market return.
    """
    v,d,r=map(num,(value,distribution,discount))
    if v<=0 or d<0 or not 0<r<1: raise ValueError("Invalid conditional roll-forward")
    remaining=v*(1+r)-d
    if remaining<0: raise ValueError("Negative remaining conditional value")
    return remaining

def hypothetical_total_return(price_start,price_end,distributions):
    """Simple arithmetic only, same share class/currency and horizon.
    Requires separately supplied hypothetical end price, not model PV.
    Gross nominal return before costs; no reinvestment.
    """
    p0,p1,d=map(num,(price_start,price_end,distributions))
    if p0<=0 or p1<0 or d<0: raise ValueError("Invalid return inputs")
    return (p1+d)/p0-1

def common_return_panel(scenario,instruments):
    """Validate an explicit common shock experiment supplied by a researcher.
    Never infer a common scenario from identical issuer-local case names.
    This does not authenticate source assertions or authorize trade use.
    """
    sid=scenario["scenario_id"]
    start=date.fromisoformat(scenario["start_date"])
    end=date.fromisoformat(scenario["end_date"])
    try: anniversary=start.replace(year=start.year+1)
    except ValueError: anniversary=start.replace(year=start.year+1,day=28)
    if not sid or end!=anniversary or scenario["currency"]!="RUB":
        raise ValueError("Common scenario horizon/currency")
    factors=scenario["shocks"]
    if not isinstance(factors,dict) or not factors: raise ValueError("Missing common shocks")
    for factor,shock in factors.items():
        if not factor or not shock["unit"] or not shock["source"]: raise ValueError("Unspecified shock")
        num(shock["value"])
    result={}
    if not instruments: raise ValueError("No instruments")
    for x in instruments:
        isin=x["isin"]
        if not isin or isin in result or x["scenario_id"]!=sid or x["start_date"]!=scenario["start_date"] or x["end_date"]!=scenario["end_date"] or x["currency"]!="RUB":
            raise ValueError("Scenario/instrument alignment")
        if not all(x.get(k) for k in ("price_source","end_price_assumption_source","distribution_assumption_source","transmission_model_id")):
            raise ValueError("Missing provenance")
        if x.get("issuer_local_scenario") is not False: raise ValueError("Local case cannot be common scenario")
        if not x.get("modeled_factors") or not set(x["modeled_factors"])<=set(factors):
            raise ValueError("Missing factor transmission")
        result[isin]=str(hypothetical_total_return(x["start_price"],x["end_price_assumption"],x["distribution_assumption"]))
    return {"scenario_id":sid,"returns":result,"status":"hypothetical_only","eligible":False}

def build(cards,baseline):
    ci=index(cards["rows"])
    profiles={}
    for p in baseline["profiles"]:
        t=p["ticker"]
        if t in profiles: raise ValueError("Duplicate baseline ticker")
        profiles[t]=p
    output=[]
    for k,c in ci.items():
        t=c.get("ticker")
        v=c.get("valuation") or {}
        cases=v.get("scenarios") or []
        p=profiles.get(t)
        calc=[]
        for s in cases:
            row={"scenario":s["scenario"],"source_status":s["status"],
                 "original_unit":s["unit"],"initial_conditional_value_rub":s.get("conditional_rub_per_share"),
                 "first_model_year_distribution_rub":None,"end_model_year_continuation_rub":None,
                 "share_basis":None,"status":"withheld","actual_start_date":None,"actual_end_date":None,
                 "market_total_return":None}
            if s.get("conditional_rub_per_share") is not None:
                if not p or p["report_period_end"]!=c["financial_period_end"]: raise ValueError("Original model period mismatch")
                classes=p["market"]["share_classes"]
                if len(classes)!=len(c["tickers"]) or {a["ticker"] for a in classes}!=set(c["tickers"]):
                    raise ValueError("Original share identity mismatch")
                flows=s["annual_assumed_distributions"]
                if not flows or any(num(f)<0 for f in flows): raise ValueError("Invalid saved distribution")
                if s["unit"]=="RUB per normalized share" and t=="SBER":
                    d=num(flows[0])
                    basis="normalized_bank_book_share_not_share_class"
                elif s["unit"]=="billion RUB" and len(classes)==1:
                    shares=num(classes[0]["issued_shares"])
                    if shares<=0 or shares!=shares.to_integral_value(): raise ValueError("Invalid issued count")
                    d=num(flows[0])*BN/shares
                    basis="original_issued_share_proxy_not_outstanding"
                else: raise ValueError("Unmatched original distribution basis")
                remaining=continuation(s["conditional_rub_per_share"],d,num(s["discount_pct"])/100)
                row.update(first_model_year_distribution_rub=rounded(d),
                           end_model_year_continuation_rub=rounded(remaining),
                           share_basis=basis,status="conditional_roll_forward_not_price_target",
                           original_discount_pct=s["discount_pct"])
            calc.append(row)
        overlays=[f for f in ("cash_evidence","industry_disclosure_evidence","metals_disclosure_evidence","bank_disclosure_evidence") if c.get(f)]
        output.append({"issuer_key":k,"ticker":t,"tickers":c["tickers"],"sector":c.get("sector"),
            "financial_period_end":c.get("financial_period_end"),"original_valuation_as_of":v.get("as_of"),
            "evidence_overlays":overlays,"conditional_cases":calc,
            "model_status":"conditional_horizon_available" if any(x["status"]!="withheld" for x in calc) else "missing_conditional_horizon",
            "required_for_market_return":["dated_share_class_price","verified_outstanding_share_and_claim_scope",
                "dated_forward_cash_and_capital_model","common_macro_shock_and_issuer_transmission",
                "independent_end_horizon_price_assumption","dividend_timing_and_entitlement"],
            "common_scenario_returns":None,"expected_total_return":None,"fair_value":None,"eligible":False})
    counts={"issuers":len(output),"conditional_horizon_issuers":sum(r["model_status"]=="conditional_horizon_available" for r in output),
            "conditional_horizon_cases":sum(x["status"]!="withheld" for r in output for x in r["conditional_cases"]),
            "withheld_cases":sum(x["status"]=="withheld" for r in output for x in r["conditional_cases"]),
            "common_scenario_returns":0,"verified_fair_values":0,"eligible":0}
    return {"research_only":True,"trading_enabled":False,"rows":output,"counts":counts,
        "limitations":["One model year is not a dated next-12-month forecast. Original model PV is rounded, so continuation is approximate.",
          "The roll-forward assumes unchanged original future flows and discount; its total return relative to model PV is mechanically the discount rate, not expected market return.",
          "Original issued share proxies retained, not newly verified outstanding shares. No equivalence to current class prices.",
          "New overlay evidence is not silently incorporated into older assumptions; source validity and period reconciliations remain pending.",
          "No common macro scenario inputs supplied. No market data refresh, price target, direction, or portfolio allocation."]}

def self_check():
    assert continuation(100,10,".2")==110
    assert hypothetical_total_return(100,90,5)==D("-.05")
    for args in [(0,1,".1"),(100,130,".1"),(100,1,"NaN")]:
        try: continuation(*args)
        except ValueError: pass
        else: raise AssertionError("Invalid roll-forward accepted")
    s={"scenario_id":"synthetic","start_date":"2026-12-20","end_date":"2027-12-20","currency":"RUB",
       "shocks":{"rate":{"unit":"pp","value":2,"source":"synthetic test"}}}
    x={"isin":"synthetic","scenario_id":"synthetic","start_date":s["start_date"],"end_date":s["end_date"],"currency":"RUB",
       "price_source":"test","end_price_assumption_source":"test","distribution_assumption_source":"test","transmission_model_id":"test",
       "modeled_factors":["rate"],"issuer_local_scenario":False,"start_price":100,"end_price_assumption":90,"distribution_assumption":5}
    assert common_return_panel(s,[x])["returns"]["synthetic"]=="-0.05"
    for bad in [dict(x,issuer_local_scenario=True),dict(x,scenario_id="other"),dict(x,end_date="2027-12-19")]:
        try: common_return_panel(s,[bad])
        except ValueError: pass
        else: raise AssertionError("Unaligned scenario accepted")

def main():
    self_check()
    cards,ch=load("integrated_issuer_research.json")
    baseline,bh=load("portfolio_engine/data/research_baseline_2026_12_19.json")
    out=build(cards,baseline)
    out["source_sha256"]={"cards":ch,"baseline":bh}
    Path("common_valuation_horizon.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("COMMON_HORIZON",json.dumps(out["counts"]))
    for r in out["rows"]:
        if r["conditional_cases"]:
            print("HORIZON_CASES",r["ticker"],json.dumps(r["conditional_cases"],ensure_ascii=False))
if __name__=="__main__": main()
