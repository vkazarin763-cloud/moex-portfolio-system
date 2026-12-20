"""Shared financing and FX diagnostics from archived evidence.

Independent factor sensitivities, not a joint macro scenario or market return.
No inference of floating-rate debt or realized FX exposure from reporting currency.
"""
import json
from pathlib import Path
from decimal import Decimal as D
from portfolio_engine.fundamentals.integrated_issuer_research import load,index
from portfolio_engine.fundamentals.common_valuation_horizon import num,rounded
from portfolio_engine.fundamentals.rual_annual_cash_base import build as rual_base

RATE_SHOCKS=(-2,0,2)
FX_SHOCKS=(-10,0,10)

def financing(short,reference_cash=None):
    """Full-year repricing of 100% of disclosed short carrying amount.
    Interest increment only; no principal repayment, tax shield or netting.
    """
    s=num(short)
    if s<0: raise ValueError("Negative debt")
    return [{"shift_pp":p,"incremental_interest_million_rub":rounded(s*num(p)/100),
        "cash_proxy_after_increment_million_rub":None if reference_cash is None else rounded(num(reference_cash)-s*num(p)/100)}
        for p in RATE_SHOCKS]

def translation(usd,fx):
    """Arithmetic translation with fixed USD flows, not economic sensitivity."""
    u,f=map(num,(usd,fx))
    if f<=0: raise ValueError("Invalid FX reference")
    return [{"fx_change_pct":p,"usd_rub_assumption":rounded(f*(1+num(p)/100)),
             "translated_million_rub":rounded(u*f*(1+num(p)/100)),
             "translation_delta_million_rub":rounded(u*f*num(p)/100)}
            for p in FX_SHOCKS]

def build(cards,baseline,x5,irao,plzl,ledger_hashes):
    ci=index(cards["rows"])
    aliases={}
    for k,c in ci.items():
        for t in c["tickers"]:
            if t in aliases: raise ValueError("Duplicate ticker alias")
            aliases[t]=k
    refs=[r for r in baseline["macro_official"]["rows"] if r["metric"]=="USD_RUB_official"]
    if len(refs)!=1 or refs[0]["unit"]!="RUB per USD" or refs[0]["effective_date"]!="2026-12-19":
        raise ValueError("FX reference scope")
    fx=num(refs[0]["value"])
    if x5["ticker"]!="X5" or x5["unit"]!="million RUB" or x5["current"]["date"]!="2026-06-30":
        raise ValueError("X5 debt basis")
    cur=x5["current"]
    if num(cur["short"])+num(cur["long"])!=num(cur["total"]):
        raise ValueError("X5 debt bridge")
    if irao["ticker"]!="IRAO" or not irao["primary_document_verified"]: raise ValueError("IRAO scope")
    n=irao["primary_notes"]
    if n["unit"]!="million RUB" or n["periods"]!=["2025-12-31","2026-09-30"]:
        raise ValueError("IRAO debt basis")
    if num(n["cash_equivalents"][-1])-num(n["short_debt"][-1])-num(n["long_debt"][-1])!=num(n["cash_less_borrowings_ex_lease"][-1]):
        raise ValueError("IRAO debt bridge")
    if plzl["ticker"]!="PLZL": raise ValueError("Gold ledger scope")
    gold=[s for s in plzl["assumptions"]["scenarios"] if s["id"]=="reference"]
    if len(gold)!=1: raise ValueError("Gold reference missing")
    g=gold[0]
    # Original illustrative USD residual: gold sales less TCC and capex.
    residual=num(g["sales_million_oz"])*(num(g["gold_usd_oz"])-num(g["tcc_usd_oz"]))-num(g["capex_million_usd"])
    rual=rual_base()
    r=rual["actuals"]["ttm"]
    u=num(r["reported_ocf"])-num(r["cash_purchases"])-num(r["financing_interest"])
    if rual["unit"]!="million USD" or u!=num(r["residual_after_purchases_and_interest"]):
        raise ValueError("RUAL cash bridge")
    by_ticker={
        "X5":{"factor":"refinancing_rate","basis_period_end":cur["date"],"short_debt_million_rub":cur["short"],
              "cash_proxy_million_rub":x5["normalized_cash_reference"],"source_sha256":ledger_hashes["x5"],
              "document_sha256":x5["source_sha256"],"status":"primary_text_visual_pending",
              "scenarios":financing(cur["short"],x5["normalized_cash_reference"]),
              "limitations":"Static annual incremental interest on 100% of short carrying amount, not observed rate reset. Cash proxy is not FCFE; no principal or tax."},
        "IRAO":{"factor":"refinancing_rate","basis_period_end":n["periods"][-1],"short_debt_million_rub":n["short_debt"][-1],
              "cash_proxy_million_rub":None,"source_sha256":ledger_hashes["irao"],"document_sha256":n["pdf_sha256"],
              "status":n["status"],"scenarios":financing(n["short_debt"][-1]),
              "limitations":"Gross incremental interest only. Interest income on financial assets, maturity dates, cash flow and leases not modeled."},
        "PLZL":{"factor":"usd_rub_translation","basis_period_end":plzl["release"]["period_end"],
              "usd_residual_million":str(residual),"source_sha256":ledger_hashes["plzl"],
              "status":"hypothetical_original_gold_cash_proxy","fx_reference":"80 from original hypothetical scenario",
              "scenarios":translation(residual,g["usd_rub"]),
              "limitations":"Constant USD TCC, volume, price and capex; translation only. Not company realized ruble cash, costs respond to FX in reality. Not annual cash forecast."},
        "RUAL":{"factor":"usd_rub_translation","basis_period_end":rual["basis_period_end"],
              "usd_residual_million":str(u),"document_sha256":rual["source_sha256"],
              "status":rual["source_status"],"fx_reference":refs[0],
              "scenarios":translation(u,fx),
              "limitations":"Historical USD TTM residual translated at a dated reference rate, not accounting translation or economic FX exposure. No forecast."}
    }
    mapped={aliases[t]:dict(v,evidence_ticker=t) for t,v in by_ticker.items()}
    if len(mapped)!=len(by_ticker): raise ValueError("Overlapping issuer diagnostic")
    rows=[{"issuer_key":k,"tickers":c["tickers"],"ticker":c.get("ticker"),
           "factor_diagnostic":mapped.get(k),"common_market_return":None,"eligible":False} for k,c in ci.items()]
    return {"research_only":True,"trading_enabled":False,"rows":rows,
            "counts":{"issuers":len(rows),"financing_diagnostics":2,"translation_diagnostics":2,"calculations":12,"common_market_returns":0,"eligible":0},
            "design":{"rate_shift_pp":list(RATE_SHOCKS),"fx_translation_shift_pct":list(FX_SHOCKS),"source":"author_hypothetical_assumptions",
                      "independent_axes":True,"probabilities":None},
            "limitations":["Financing rate and valuation discount rate are distinct. Do not combine without an explicit joint scenario.",
                "FX percentage shocks use each original basis; not shared absolute USD/RUB levels or causal issuer sensitivities.",
                "No assumptions about debt maturity timing or deposit income, FX cost transmission, hedging, dividend capacity or future prices.",
                "No ranking, allocation or trading."]}

def main():
    cards,ch=load("integrated_issuer_research.json")
    discount,dh=load("common_discount_sensitivity.json")
    baseline,bh=load("portfolio_engine/data/research_baseline_2026_12_19.json")
    if discount["source_sha256"]["cards"]!=ch or discount["source_sha256"]["baseline"]!=bh:
        raise ValueError("Discount lineage")
    root=Path("portfolio_engine/fundamentals")
    x5,xh=load(root/"x5_debt_research_2026_06_30.json")
    irao,ih=load(root/"irao_disclosure_research.json")
    plzl,ph=load(root/"plzl_delayed_distribution_evidence_2026_12_20.json")
    out=build(cards,baseline,x5,irao,plzl,{"x5":xh,"irao":ih,"plzl":ph})
    out["source_sha256"]={"cards":ch,"discount":dh,"baseline":bh,"x5":xh,"irao":ih,"plzl":ph}
    Path("operating_factor_diagnostics.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("OPERATING_FACTORS",json.dumps(out["counts"]))
    for r in out["rows"]:
        if r["factor_diagnostic"]: print("FACTOR_CASE",r["factor_diagnostic"]["evidence_ticker"],json.dumps(r["factor_diagnostic"],ensure_ascii=False))
if __name__=="__main__": main()
