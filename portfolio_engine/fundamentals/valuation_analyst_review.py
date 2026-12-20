"""Bounded public financial hypothesis pilot, never promotes forecasts."""
import json
from pathlib import Path
import time
import requests
from portfolio_engine.fundamentals.sector_model_engine import load
from portfolio_engine.fundamentals import issuer_analyst_research as ai

def main():
    q,qh=load("valuation_analyst_queue.json")
    s,sh=load("sector_model_engine.json")
    v,vh=load("valuation_engine.json")
    if q["source_sha256"]!={"sector":sh,"valuation":vh}: raise ValueError("Queue lineage")
    results=[]; failures=[]; limited=set(); last=None
    for t in ("RUAL","RTKM"):
        rows=[r for r in q["rows"] if r["ticker"]==t]
        if len(rows)!=1: raise ValueError("Issuer scope")
        r=rows[0]
        if r["promotion_allowed"] is not False or r["route"]!="collect_missing_financial_inputs": raise ValueError("Route scope")
        facts=[{"id":f["id"],"type":"financial","data":{**f["data"],"period_end":f["period_end"]},"status":f["source_status"]} for f in r["facts"]]
        p={"ticker":t,"facts":facts,"limitations":["Public consolidated dated PDF text, visual review pending. Preserve metric definitions and currencies. Do not infer cash flow from EBITDA or OIBDA. Missing valuation inputs: "+json.dumps(r["missing_inputs"],ensure_ascii=False)]}
        for provider in ("groq","gigachat"):
            if provider in limited: continue
            try:
                if provider=="groq":
                    if last is not None: time.sleep(max(0,22-(time.monotonic()-last)))
                    last=time.monotonic()
                reviews,model=ai.call([p],provider)
                results.append({"ticker":t,"provider":provider,"model":model,"review":reviews[0],"facts":r["facts"],"status":"unverified_hypotheses_only","promotion_allowed":False})
                break
            except ai.ProviderModeration:
                failures.append({"ticker":t,"provider":provider,"stage":"moderation_deferred"}); break
            except ai.ProviderRateLimit:
                limited.add(provider); failures.append({"ticker":t,"provider":provider,"stage":"rate_limit"})
            except (ValueError,TypeError,KeyError,IndexError,AttributeError,requests.RequestException,ai.ProviderFailure) as e:
                failures.append({"ticker":t,"provider":provider,"stage":type(e).__name__})
    out={"research_only":True,"trading_enabled":False,"queue_sha256":qh,"results":results,"failures":failures,"new_assumptions":[],"fair_value":None,"investment_signal":None}
    Path("valuation_analyst_review.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print("VALUATION_ANALYST_REVIEW",json.dumps({"completed":[r["ticker"] for r in results],"failures":failures}),flush=True)
    if len(results)!=2: raise SystemExit("Partial hypothesis coverage")
if __name__=="__main__": main()
