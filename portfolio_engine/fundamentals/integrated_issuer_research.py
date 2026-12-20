"""Integrated evidence cards. No scoring, signals, or allocation."""
import json
from pathlib import Path
from hashlib import sha256
from collections import Counter
from datetime import datetime,timezone,date

def load(path,optional=False):
    p=Path(path)
    if optional and not p.exists(): return None,None
    raw=p.read_bytes(); d=json.loads(raw)
    if d.get("research_only") is not True or d.get("trading_enabled") is not False: raise ValueError("Research scope: "+path)
    return d,sha256(raw).hexdigest()

def index(rows):
    out={}
    for r in rows:
        k=r["issuer_key"]
        if k in out or not r["tickers"] or len(set(r["tickers"]))!=len(r["tickers"]): raise ValueError("Issuer identity")
        if any(r.get(f) is not None for f in ("fair_value","investment_signal","portfolio_allocation")): raise ValueError("Unexpected promoted output")
        out[k]=r
    return out

def same(a,b):
    if {k:r["tickers"] for k,r in a.items()}!={k:r["tickers"] for k,r in b.items()}: raise ValueError("Issuer coverage mismatch")

def main():
    s,sh=load("sector_model_engine.json")
    v,vh=load("valuation_engine.json")
    q,qh=load("valuation_analyst_queue.json")
    if v["source_sha256"]["sector"]!=sh or q["source_sha256"]!={"sector":sh,"valuation":vh}: raise ValueError("Financial lineage")
    si,vi,qi=map(index,(s["rows"],v["rows"],q["rows"]))
    same(si,vi); same(si,qi)
    f,fh=load("annual_cash_forecast.json",True)
    c,ch=load("forecast_coverage.json",True)
    if bool(f)!=bool(c): raise ValueError("Incomplete forecast lineage")
    fi={}; ci={}
    if c:
        if c["source_sha256"]!={"queue":qh,"forecast":fh} or f.get("promotion_allowed") is not False: raise ValueError("Forecast lineage")
        ci=index(c["rows"]); same(si,ci)
        for row in f["rows"]:
            t=row["ticker"]
            if t in fi or row.get("promotion_allowed") is not False: raise ValueError("Forecast scope")
            fi[t]=row
        if set(fi)!={r["forecast_ticker"] for r in ci.values() if r["forecast_ticker"]}: raise ValueError("Forecast coverage")
    m,mh=load("current_market_cycle.json",True); mi={}
    market_usable=False
    if m:
        if m["source_sha256"]["baseline"]!=s["source_sha256"]["baseline"] or m["source_sha256"]["versioned_checkpoint"]!=s["source_sha256"]["checkpoint"]: raise ValueError("Market lineage")
        mi=index(m["rows"]); same(si,mi)
        listing=m["sources"]["listing"]
        observed=datetime.fromisoformat(m["observed_at"])
        age=(datetime.now(timezone.utc)-observed).total_seconds()
        market_usable=listing["status"]=="complete" and listing.get("universe_requires_reconciliation") is False and 0<=age<=86400
    a,ah=load("valuation_analyst_review.json",True); ai={}; tasks={}
    if a:
        if a["queue_sha256"]!=qh: raise ValueError("Analyst lineage")
        for r in a["results"]:
            t=r["ticker"]
            if t in ai or r.get("promotion_allowed") is not False or r["status"]!="unverified_hypotheses_only": raise ValueError("Analyst scope")
            matches=[x for x in qi.values() if x["ticker"]==t]
            if len(matches)!=1 or matches[0]["facts"]!=r["facts"]: raise ValueError("Analyst evidence")
            ai[t]=r
        for t in a.get("disclosure_tasks",[]):
            if t["ticker"] not in ai or t.get("forecast_promotion_allowed") is not False: raise ValueError("Analyst task scope")
            tasks.setdefault(t["ticker"],[]).append(t)
    rows=[]
    for k,x in si.items():
        y=vi[k]; z=qi[k]; t=x.get("ticker")
        if y["period_end"]!=x["period_end"] or y["ticker"]!=t or z.get("ticker")!=t: raise ValueError("Financial period or ticker mismatch")
        forecast=fi.get(ci.get(k,{}).get("forecast_ticker"))
        if forecast and (forecast["ticker"] not in x["tickers"] or forecast.get("basis_period_end")!=x["period_end"]): raise ValueError("Forecast period mismatch")
        market=mi.get(k) if market_usable else None
        news_status=m["sources"]["news"]["status"] if market else "unavailable_or_stale"
        news_topics=market["news_review_topics"] if market and news_status=="complete" else None
        review_fields=market["financial_fields_to_verify"] if news_topics is not None else None
        analyst=ai.get(t)
        # Work routing is not an issuer quality or investment score.
        actions=[]
        if news_topics is not None and (review_fields or market["news_reporting_watch"]): actions.append("verify_primary_news_disclosures")
        if market and market["index_document_watch"]: actions.append("verify_index_document_period")
        if not x.get("sector"): actions.append("identify_group_and_primary_source")
        else:
            actions.append(ci.get(k,{}).get("next_action","assemble_annual_forecast_inputs"))
            if y["missing_for_fundamental_valuation"]: actions.append("resolve_valuation_inputs")
        if tasks.get(t): actions.append("resolve_independent_analyst_evidence_requests")
        rows.append({"issuer_key":k,"tickers":x["tickers"],"ticker":t,"sector":x.get("sector"),
            "financial_period_end":x["period_end"],"financial_source_status":x.get("source_status"),
            "financial_facts":z["facts"],"sector_diagnostic":x.get("result"),"sector_status":x["status"],
            "annual_cash_research":forecast,"forecast_status":ci.get(k,{}).get("forecast_status","not_run"),
            "valuation":{"as_of":v["as_of"],"forward_status":y["forward_status"],"scenarios":y["scenarios"],
                "reverse_status":y["reverse_status"],"reverse_requirements":y["reverse_requirements"],
                "market_reference_date":y.get("market_reference_date"),"market_reference_basis":y.get("market_reference_basis"),
                "missing_inputs":y["missing_for_fundamental_valuation"]},
            "current_context":{"news_status":news_status,"review_topics":news_topics,"financial_fields_to_verify":review_fields,
                "disclosure_watch":market["index_document_watch"] if market else None,
                "same_period_cash_recalculation":market["cash_research_recalculated"] if market and market["financial_period_end"]==x["period_end"] else None,
                "financial_baseline_changed":False,"macro_impact":"not_quantified"},
            "analyst":{"status":analyst["status"],"provider":analyst["provider"],"model":analyst["model"],
                "review":analyst["review"],"disclosure_tasks":tasks.get(t,[]),
                "reused_from_run":analyst.get("reused_from_run"),"reviewed_at":analyst.get("reviewed_at")} if analyst else None,
            "research_actions":list(dict.fromkeys(actions)),"score":None,"fair_value":None,"investment_signal":None,"portfolio_allocation":None})
    counts={"issuers":len(rows),"sector_research":sum(bool(r["sector"]) for r in rows),
        "annual_scenarios":sum(bool((r["annual_cash_research"] or {}).get("scenarios")) for r in rows),
        "annual_partial":sum(bool(r["annual_cash_research"]) and not (r["annual_cash_research"] or {}).get("scenarios") for r in rows),
        "conditional_valuation":sum(bool(r["valuation"]["scenarios"]) for r in rows),
        "analyst_hypotheses":sum(bool(r["analyst"]) for r in rows),
        "historical_analyst_reviews":sum(bool((r["analyst"] or {}).get("reused_from_run")) for r in rows),
        "news_review":sum(bool(r["current_context"]["review_topics"]) for r in rows),
        "verified_fair_values":0}
    out={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),
        "source_sha256":{"sector":sh,"valuation":vh,"queue":qh,"annual":fh,"forecast_coverage":ch,"market":mh,"analyst":ah},
        "market_context_usable":market_usable,"market_observed_at":m["observed_at"] if m else None,
        "macro_context":m["sources"]["macro"] if market_usable else None,
        "critic_status":a.get("critic_status") if a else None,"counts":counts,"rows":rows,
        "limitations":["No composite score or ranking: financial metrics, news watches and hypotheses are not independent additive evidence.",
            "News topics are aggregate candidate counts/classifications, not verified events or sentiment. No raw provider content passed to AI.",
            "Macro reference observations are not issuer sensitivity or forecasts. Dated valuation references are not live prices.",
            "Missing inputs and stale/missing context are not neutral or negative investment evidence. Conditional projections are not fair values."]}
    Path("integrated_issuer_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Интегральное исследование эмитентов","", "Охват: "+str(counts),"", "| Эмитент | Отрасль | Годовой прогноз | Сценарная оценка | ИИ-гипотезы |","|---|---|---|---|---|"]
    for r in rows:
        if r["sector"]:
            lines.append("| "+" | ".join([r["ticker"],r["sector"],r["forecast_status"],r["valuation"]["forward_status"],"есть" if r["analyst"] else "нет"])+" |")
    lines+=["","Подтверждённых справедливых стоимостей: 0. Торговля отключена."]
    Path("integrated_issuer_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("INTEGRATED_RESEARCH",json.dumps(counts),flush=True)
if __name__=="__main__": main()
