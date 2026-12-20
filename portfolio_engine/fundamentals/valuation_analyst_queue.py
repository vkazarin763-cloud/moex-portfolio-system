"""Source-bound analyst research queue. No automatic forecast promotion."""
import json
from pathlib import Path
from collections import Counter
from portfolio_engine.fundamentals.sector_model_engine import load

def main():
    sector,sh=load("sector_model_engine.json")
    valuation,vh=load("valuation_engine.json")
    if valuation["source_sha256"]["sector"]!=sh:
        raise ValueError("Sector lineage mismatch")
    v={r["issuer_key"]:r for r in valuation["rows"]}
    if len(v)!=len(sector["rows"]) or set(v)!={r["issuer_key"] for r in sector["rows"]}:
        raise ValueError("Issuer coverage mismatch")
    rows=[]
    for s in sector["rows"]:
        r=v[s["issuer_key"]]
        if r["tickers"]!=s["tickers"]: raise ValueError("Identity mismatch")
        facts=[]
        for i,m in enumerate(s.get("metrics_used",[])):
            facts.append({"id":chr(65+i),"type":"financial","data":m,
                          "period_end":s["period_end"],"source_url":s["source_url"],
                          "source_status":s["source_status"],"source_ledger_sha256":s["source_ledger_sha256"]})
        route="review_existing_assumptions" if r["scenarios"] else "collect_missing_financial_inputs" if facts else "identify_group_and_source"
        rows.append({"issuer_key":s["issuer_key"],"tickers":s["tickers"],"ticker":s.get("ticker"),
                     "route":route,"facts":facts,"missing_inputs":r["missing_for_fundamental_valuation"],
                     "existing_assumptions":[x["assumptions"] for x in r["scenarios"]],
                     "new_assumptions":[],"promotion_allowed":False,"fair_value":None,"investment_signal":None})
    counts=dict(Counter(r["route"] for r in rows))
    out={"research_only":True,"trading_enabled":False,"source_sha256":{"sector":sh,"valuation":vh},
         "counts":counts,"rows":rows,"limitations":["Queue only; no provider inference or new forecast.",
         "Existing assumptions are hypotheses, not facts. Missing financial data must not be invented."]}
    Path("valuation_analyst_queue.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print("VALUATION_ANALYST_QUEUE",json.dumps(counts),flush=True)
if __name__=="__main__": main()
