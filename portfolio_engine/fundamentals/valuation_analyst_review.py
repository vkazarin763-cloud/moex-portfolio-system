"""Bounded public financial hypothesis pilot, never promotes forecasts."""
import json
from pathlib import Path
import time
import requests
from portfolio_engine.fundamentals.sector_model_engine import load
from portfolio_engine.fundamentals import issuer_analyst_research as ai
from portfolio_engine.fundamentals import multi_agent_research as critic

def main():
    q,qh=load("valuation_analyst_queue.json")
    s,sh=load("sector_model_engine.json")
    v,vh=load("valuation_engine.json")
    if q["source_sha256"]!={"sector":sh,"valuation":vh}: raise ValueError("Queue lineage")
    ai.SYSTEM += "\nВыручка от реализации не является физическим объемом продаж. Без данных об объемах и ценах не утверждай их изменение. Запрещены утверждения причинности: используй условные объяснения. Валовые обязательства не равны чистому долгу. Отдельно указывай, какие данные отсутствуют."
    results=[]; failures=[]; limited=set(); last=None
    targets=("RUAL","RTKM","PLZL")
    for t in targets:
        rows=[r for r in q["rows"] if r["ticker"]==t]
        if len(rows)!=1: raise ValueError("Issuer scope")
        r=rows[0]
        if r["promotion_allowed"] is not False or r["route"] not in {"collect_missing_financial_inputs","review_existing_assumptions"}: raise ValueError("Route scope")
        facts=[{"id":f["id"],"type":"financial","data":{**f["data"],"period_end":f["period_end"]},"status":f["source_status"]} for f in r["facts"]]
        p={"ticker":t,"facts":facts,"limitations":["Public consolidated dated PDF text, visual review pending. Preserve metric definitions and currencies. Do not infer cash flow from EBITDA or OIBDA. Revenue growth does not establish physical sales volume growth. A revenue line is not a volume measure. Never assert causal mechanisms; distinguish observed changes from conditional explanations. Do not infer net debt or interest coverage from gross liabilities. Missing valuation inputs: "+json.dumps(r["missing_inputs"],ensure_ascii=False)]}
        for provider in ("groq","gigachat"):
            if provider in limited: continue
            try:
                if provider=="groq":
                    if last is not None: time.sleep(max(0,22-(time.monotonic()-last)))
                    last=time.monotonic()
                reviews,model=ai.call([p],provider)
                results.append({"ticker":t,"provider":provider,"model":model,"review":reviews[0],"evidence":p,"facts":r["facts"],"status":"unverified_hypotheses_only","promotion_allowed":False})
                break
            except ai.ProviderModeration:
                failures.append({"ticker":t,"provider":provider,"stage":"moderation_deferred"}); break
            except ai.ProviderRateLimit:
                limited.add(provider); failures.append({"ticker":t,"provider":provider,"stage":"rate_limit"})
            except (ValueError,TypeError,KeyError,IndexError,AttributeError,requests.RequestException,ai.ProviderFailure) as e:
                failures.append({"ticker":t,"provider":provider,"stage":type(e).__name__})
    items=critic.critique_input([r for r in results if r["provider"]=="groq"])
    critiques=[]; critic_status="not_available"
    if items:
        try:
            critic.SYSTEM += "\nНе путай денежную выручку с физическим объемом реализации, EBITDA со свободным денежным потоком, обязательства с чистым долгом."
            critiques,critic_status=critic.critic(items)
        except (ValueError,TypeError,KeyError,IndexError,AttributeError,requests.RequestException) as e:
            critic_status="failed_"+type(e).__name__
    print("VALUATION_CRITIC",json.dumps({"status":critic_status,"expected":len(items),"reviews":critiques},ensure_ascii=False),flush=True)
    out={"critic_status":critic_status,"critiques":critiques,"research_only":True,"trading_enabled":False,"queue_sha256":qh,"results":results,"failures":failures,"new_assumptions":[],"fair_value":None,"investment_signal":None}
    by_id={x["id"]:x for x in critiques}
    tasks=[]
    for result in results:
        for idx,h in enumerate(result["review"]["hypotheses"],1):
            key=result["ticker"]+":"+str(idx)
            review=by_id.get(key)
            tasks.append({"id":key,"ticker":result["ticker"],"evidence_ids":h["evidence_ids"],"author_check":h["check"],"critic_verdict":review["verdict"] if review else "not_reviewed","required_disclosure":review["required_evidence"] if review else h["check"],"status":"source_collection_required","forecast_promotion_allowed":False})
    out["disclosure_tasks"]=tasks
    print("VALUATION_DISCLOSURE_TASKS",json.dumps(tasks,ensure_ascii=False),flush=True)
    Path("valuation_analyst_review.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    for result in results:
        print("VALUATION_HYPOTHESES",json.dumps({"ticker":result["ticker"],"review":result["review"],"status":result["status"]},ensure_ascii=False),flush=True)
    print("VALUATION_ANALYST_REVIEW",json.dumps({"completed":[r["ticker"] for r in results],"failures":failures}),flush=True)
    if len(results)!=len(targets): raise SystemExit("Partial hypothesis coverage")
if __name__=="__main__": main()
