"""Offline extension of integrated issuer research; preserves original dates and bases."""
import json
from pathlib import Path
from hashlib import sha256
from datetime import datetime, timezone, date
from collections import Counter
from portfolio_engine.fundamentals.integrated_issuer_research import load,index

LEDGERS={
 "X5":("x5_cashflow_forward_scenarios.json","x5_financing_bridge_2026_06_30.json","x5_debt_research_2026_06_30.json","x5_normalized_cash_valuation_research.json"),
 "NVTK":("nvtk_cashflow_forward_scenarios.json","nvtk_disclosed_annual_cashflow.json"),
 "RTKM":("rtkm_cash_capacity_research.json",),
}

def attach(cards,cash,root):
    ci=index(cards["rows"])
    tickers={}
    for k,r in ci.items():
        for t in r["tickers"]:
            if t in tickers: raise ValueError("Ambiguous ticker mapping")
            tickers[t]=k
    by_issuer={}
    def add(t,kind,record,h):
        if t not in tickers: raise ValueError("Unknown evidence ticker: "+t)
        by_issuer.setdefault(tickers[t],[]).append({"ticker":t,"kind":kind,"sha256":h,"data":record})
    for r in cash["rows"]:
        if r.get("fair_value") is not None or r.get("distributable_cash") is not None or r.get("eligible_for_valuation") is True: raise ValueError("Promoted cash research")
        add(r["ticker"],"shared_cashflow",r,None)
    for t,names in LEDGERS.items():
        for name in names:
            raw=(root/name).read_bytes()
            r=json.loads(raw)
            if r["ticker"]!=t or r["research_only"] is not True or r["trading_enabled"] is not False or r["eligible_for_valuation"] is not False: raise ValueError("Ledger scope")
            add(t,name,r,sha256(raw).hexdigest())
    # Archived news is a research lead only; never represented as current.
    for k,r in ci.items():
        r["cash_evidence"]=by_issuer.get(k,[])
        ctx=r["current_context"]
        r["archived_news_context"]={"observed_at":cards.get("market_observed_at"),
          "source_status":ctx["news_status"],"review_topics":ctx["review_topics"],
          "financial_fields_to_verify":ctx["financial_fields_to_verify"],"current":False}
        r["research_actions"]=list(dict.fromkeys(r["research_actions"]+
          (["review_cash_scope_and_missing_financing"] if r["cash_evidence"] else [])))
    counts={"issuers":len(ci),"cash_evidence_issuers":len(by_issuer),
        "calculated_cash_issuers":len({tickers[r["ticker"]] for r in cash["rows"] if "current_residual" in r}),
        "additional_ledger_issuers":len({tickers[t] for t in LEDGERS}),
        "archived_news_review_issuers":sum(bool(r["archived_news_context"]["review_topics"]) for r in ci.values()),
        "validated_portfolio_eligible":0}
    cards["cash_overlay_counts"]=counts
    cards["cash_overlay_generated_at"]=datetime.now(timezone.utc).isoformat()
    cards["market_context_usable"]=False
    cards["limitations"].append("Offline overlay: original financial and news dates retained; archived news is not current. Different cash bases and scenario methods must not be ranked or aggregated.")
    return counts

def main():
    cards,h=load("integrated_issuer_research.json")
    cash,ch=load("shared_cashflow_research.json")
    counts=attach(cards,cash,Path(__file__).parent)
    cards["cash_overlay_input_sha256"]={"integrated_cards":h,"shared_cashflow":ch}
    Path("integrated_issuer_research.json").write_text(json.dumps(cards,ensure_ascii=False,indent=2),encoding="utf-8")
    print("CASH_OVERLAY",json.dumps(counts),flush=True)

if __name__=="__main__": main()
