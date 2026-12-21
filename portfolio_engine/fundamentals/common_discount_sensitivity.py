"""Shared discount-rate sensitivity on existing conditional distributions.

This is a common valuation-factor shock, not a calibrated macro forecast.
Policy rate, risk-free curve and issuer risk premium are different variables.
Cash flows and terminal growth stay unchanged: no operating transmission,
market price prediction, expected returns, ranking, or investment decision.
"""
from decimal import Decimal as D
from pathlib import Path
import json
from portfolio_engine.fundamentals.integrated_issuer_research import load,index,same
from portfolio_engine.fundamentals.common_valuation_horizon import num,rounded
from portfolio_engine.fundamentals.distribution_model import distribution_pv
from portfolio_engine.fundamentals.valuation_engine import bank_value

BN=D(10)**9
SHOCKS={"discount_minus_2pp":D(-2),"discount_unchanged":D(0),"discount_plus_2pp":D(2)}

def reprice(t,s,p,shock):
    r=(num(s["discount_pct"])+num(shock))/100
    g=None if s["terminal_growth_pct"] is None else num(s["terminal_growth_pct"])/100
    if not 0<r<1 or (g is not None and not 0<=g<r):
        raise ValueError("Invalid shocked discount and terminal growth")
    if t=="SBER":
        a=s["assumptions"]
        # Same normalized opening book and assumptions as original valuation.
        # Opening book loaded from the original evidence ledger, not inferred.
        b=num(p["book"])
        div,pv,terminal,ri,tp=bank_value(b,num(a["annual_model_roe_pct"])/100,
            num(a["annual_payout_pct"])/100,num(a["terminal_model_roe_pct"])/100,g,r)
        if s["unit"]!="RUB per normalized share" or any(abs(num(x)-num(y))>D("0.000001") for x,y in zip(div,s["annual_assumed_distributions"])) or len(div)!=len(s["annual_assumed_distributions"]):
            raise ValueError("Bank cashflow differs from original")
        return pv+terminal,terminal
    if s["unit"]!="billion RUB" or p["shares"]<=0:
        raise ValueError("Original cashflow unit or capital basis")
    pv,terminal=distribution_pv(s["annual_assumed_distributions"],r,g)
    return (pv+terminal)*BN/p["shares"],terminal*BN/p["shares"]

def build(cards,horizon,baseline,bank):
    ci=index(cards["rows"])
    hi=index(horizon["rows"])
    same(ci,hi)
    profiles={p["ticker"]:p for p in baseline["profiles"]}
    rows=[]
    for k,c in ci.items():
        t=c["ticker"]
        prior=c["valuation"]["scenarios"]
        cases=[]
        for s in prior:
            item={"local_case":s["scenario"],"status":"withheld_original_case","shocks":None}
            if s["conditional_rub_per_share"] is not None:
                p=profiles[t]
                classes=p["market"]["share_classes"]
                if {x["ticker"] for x in classes}!=set(c["tickers"]) or p["report_period_end"]!=c["financial_period_end"]:
                    raise ValueError("Original profile scope")
                if t=="SBER":
                    if bank["ticker"]!=t or bank["actual"]["period_end"]!=c["financial_period_end"]:
                        raise ValueError("Bank ledger identity")
                    ref={"book":num(bank["actual"]["book_value_per_share_rub"])}
                else:
                    if len(classes)!=1: raise ValueError("Unsupported share classes")
                    ref={"shares":num(classes[0]["issued_shares"])}
                base,terminal=reprice(t,s,ref,0)
                if base<=0 or abs(base-num(s["conditional_rub_per_share"]))>D(".011"):
                    raise ValueError("Cannot reproduce original value: "+t+" "+s["scenario"])
                shock_rows=[]
                for name,shock in SHOCKS.items():
                    val,term=reprice(t,s,ref,shock)
                    shock_rows.append({"id":name,"discount_shift_pp":str(shock),
                        "conditional_value_rub":rounded(val),
                        "conditional_value_change_pct":rounded(100*(val/base-1)),
                        "terminal_share_pct":rounded(100*term/val)})
                item.update(status="conditional_discount_sensitivity",shocks=shock_rows,
                    share_basis="normalized_book_share" if t=="SBER" else "original_issued_share_proxy",
                    cashflow_transmission="held_fixed_not_modeled",market_return=None)
            cases.append(item)
        rows.append({"issuer_key":k,"ticker":t,"tickers":c["tickers"],"cases":cases,
                     "common_macro_return":None,"eligible":False})
    counts={"issuers":len(rows),"modeled_issuers":sum(any(s["shocks"] for s in r["cases"]) for r in rows),
            "modeled_local_cases":sum(bool(s["shocks"]) for r in rows for s in r["cases"]),
            "shock_calculations":sum(len(s["shocks"] or []) for r in rows for s in r["cases"]),
            "market_returns":0,"eligible":0}
    return {"research_only":True,"trading_enabled":False,"rows":rows,"counts":counts,
        "shock_design":{"factor":"equity_discount_rate","unit":"percentage_points","source":"author_hypothetical_assumption_not_forecast","levels":{k:str(v) for k,v in SHOCKS.items()},
        "cash_flows":"held_fixed","terminal_growth":"held_fixed","probabilities":None},
        "unmodeled_channels":["policy_rate_to_net_interest_margin_and_funding","fx_to_realized_prices_costs_and_debt",
            "oil_gas_metals_gold_prices_to_realized_revenue","inflation_and_demand_to_margin_and_working_capital",
            "credit_losses_and_risk_weighted_assets_to_bank_distributions","issuer_news_and_regulation"],
        "limitations":["Common discount-rate shift only, not a policy rate scenario or a common market return.",
            "Local operating assumptions are distinct and never combined as a common joint state.",
            "No new financial facts or calibration, no risk premium estimate or probability.",
            "No price targets, market returns, selection, sizing or trading."]}

def main():
    c,ch=load("integrated_issuer_research.json")
    h,hh=load("common_valuation_horizon.json")
    b,bh=load("portfolio_engine/data/research_baseline_2026_12_19.json")
    bank,bankh=load("portfolio_engine/fundamentals/sber_conditional_equity_evidence_2026_12_20.json")
    if h["source_sha256"]!={"cards":ch,"baseline":bh}:
        raise ValueError("Horizon lineage mismatch")
    out=build(c,h,b,bank)
    out["source_sha256"]={"cards":ch,"horizon":hh,"baseline":bh,"bank":bankh}
    Path("common_discount_sensitivity.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("COMMON_DISCOUNT",json.dumps(out["counts"]))
    for r in out["rows"]:
        if r["cases"]:
            print("DISCOUNT_CASES",r["ticker"],json.dumps(r["cases"]))
if __name__=="__main__": main()
