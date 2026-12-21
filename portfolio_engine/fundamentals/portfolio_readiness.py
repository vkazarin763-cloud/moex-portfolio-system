"""Evidence readiness, not investment ranking or execution."""
import json
from pathlib import Path
from collections import Counter
from portfolio_engine.fundamentals.integrated_issuer_research import load,index,same

def build(cards,portfolio):
    ci=index(cards["rows"])
    pi=index(portfolio["rows"])
    same(ci,pi)
    rows=[]
    for k,c in ci.items():
        p=pi[k]
        gates={
            "issuer_sector": "present" if c.get("sector") else "missing",
            "financial_facts": "present_unverified" if c.get("financial_facts") else "missing",
            "cash_evidence": "present_unverified" if c.get("cash_evidence") else "missing",
            "verified_valuation": "missing",
            "current_market_and_liquidity": "missing",
            "instrument_eligibility": "missing",
            "debt_or_regulatory_capital": "missing",
            "common_scenario_returns": "missing",
            "news_review": "pending" if c["current_context"].get("financial_fields_to_verify") else "not_established",
        }
        # Prioritize research work, not securities or direction.
        if gates["news_review"]=="pending":
            route="review_primary_disclosure"
        elif not c.get("sector"):
            route="identify_sector_and_group_source"
        elif not c.get("financial_facts"):
            route="obtain_group_financial_facts"
        elif not c.get("cash_evidence") and not c.get("annual_cash_research"):
            route="obtain_sector_specific_cash_or_capital_inputs"
        else:
            route="resolve_model_and_market_evidence"
        rows.append({"issuer_key":k,"tickers":c["tickers"],"ticker":c.get("ticker"),
            "gates":gates,"next_research_route":route,"research_actions":c["research_actions"],
            "existing_gaps":p["research_gaps"],"eligible":False,"direction":None,"weight":None})
    return {"research_only":True,"trading_enabled":False,"rows":rows,
        "counts":{"issuers":len(rows),"eligible":0,"routes":dict(Counter(r["next_research_route"] for r in rows))},
        "limitations":["Presence is not verification. No gate may promote a security from conditional or archived evidence.",
          "News review routes are work priorities, not directional signals. No portfolio allocation or orders.",
          "Current pilot deliberately withholds all eligibility until validated evidence adapters exist."]}

def main():
    c,h=load("integrated_issuer_research.json")
    p,ph=load("portfolio_research_engine.json")
    if p["source_sha256"]!=h: raise ValueError("Portfolio lineage mismatch")
    out=build(c,p)
    out["source_sha256"]={"cards":h,"portfolio":ph}
    Path("portfolio_readiness.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print("PORTFOLIO_READINESS",json.dumps(out["counts"]),flush=True)
if __name__=="__main__": main()
