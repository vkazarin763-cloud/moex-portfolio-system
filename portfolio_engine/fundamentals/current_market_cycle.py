"""One current-market research cycle; no trading or provider content publication."""
import json,re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone,date
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
from portfolio_engine.data import moex_listing_inventory,cbr_macro_snapshot,finam_current_news
from portfolio_engine.data.issuer_disclosure_inventory import SOURCES,scan
from portfolio_engine.fundamentals import primary_cashflow_refresh

def load(path):
    raw=Path(path).read_bytes(); d=json.loads(raw)
    if d.get("research_only") is not True or d.get("trading_enabled") is not False: raise ValueError("Nonresearch input")
    return d,sha256(raw).hexdigest()

def listing(previous):
    moex_listing_inventory.main()
    d=json.loads(Path("moex_listing_inventory.json").read_bytes())
    old={x["secid"]:x for x in previous["instruments"]}
    new={x["secid"]:x for x in d["shares"]}
    if len(new)!=d["share_count"] or not new: raise ValueError("Listing coverage")
    common=set(old)&set(new)
    changed=[t for t in sorted(common) if any(old[t].get(k)!=new[t].get(k) for k in ("isin","boardid","listlevel"))]
    return {"status":"complete","observed_at":d["observed_at"],"shares":len(new),
        "by_level":d["shares_by_level"],"added":sorted(set(new)-set(old)),"removed":sorted(set(old)-set(new)),
        "changed_identity_or_listing":changed,"unchanged":len(common)-len(changed),
        "universe_requires_reconciliation":bool(changed or set(new)!=set(old)),
        "limitations":"Exchange listing only, not current liquidity, access eligibility or trade prices."}

def macro(baseline,now):
    d=cbr_macro_snapshot.build()
    old={x["metric"]:x for x in baseline["macro_official"]["rows"]}
    rows=[]
    for r in d["rows"]:
        prior=old.get(r["metric"])
        change=None
        if prior and prior["unit"]==r["unit"] and r["effective_date"]>=prior["effective_date"]:
            change=str(D(r["value"])-D(prior["value"]))
        rows.append({"metric":r["metric"],"value":r["value"],"unit":r["unit"],"effective_date":r["effective_date"],
            "age_days":r["age_calendar_days"],"source_url":r["source_url"],"source_sha256":r["source_sha256"],
            "change_from_dated_baseline":change,"baseline_effective_date":prior["effective_date"] if prior else None})
    return {"status":"complete" if d["complete"] else "partial","observed_at":d["observed_at"],"rows":rows,"errors":d["errors"],
      "limitations":"Reference values and change from fixed baseline, not price forecast or issuer-specific impact."}

# Research dependencies, not forecasts or automatic changes to financial inputs.
REVIEW_FIELDS={
 "reporting":["revenue","operating_profit","net_income","operating_cash_flow"],
 "dividends":["approved_distribution","eligible_shares","cash_coverage"],
 "debt":["gross_debt","cash","interest_expense","maturity_schedule"],
 "investment":["capital_expenditure","project_commitments","operating_cash_flow"],
 "sanctions":["market_access","revenue_exposure","costs","asset_impairment"],
 "corporate":["share_count","ownership_scope","transaction_terms"],
 "operations":["production_volume","sales_volume","realized_prices"],
 "budget":["capital_expenditure","management_guidance"],
}

def news(groups):
    # Build in memory; do not write raw provider bodies, headlines, identifiers or links to public artifacts/logs.
    d=finam_current_news.build(groups)
    counts={}
    for t in sorted(d["coverage"]):
        rows=[r for r in d["links"] if r["ticker"]==t]
        counts[t]={"linked_publications":len(rows),"review_candidates":sum(r["eligible_for_human_review"] for r in rows),
            "tagged_disclosure_watches":sum(r["state"]=="tagged_disclosure_watch" for r in rows),
            "review_topics":sorted({topic for r in rows if r["eligible_for_human_review"] or r["state"]=="tagged_disclosure_watch" for topic in r["title_topics"]}),
            "topic_counts":dict(Counter(topic for r in rows if r["state"]!="provider_moderation_deferred" for topic in r["title_topics"])),
            "reporting_or_operations_candidates":sum(r["eligible_for_human_review"] and bool(set(r["title_topics"])&{"reporting","operations"}) for r in rows)}
    return {"status":"complete" if d["complete"] else "partial","start":d["start"],"end":d["end"],"coverage":counts,
        "publications_seen":d["unique_publications_seen"],"moderation_excluded":d["moderation_excluded"],"groups_with_linked_publications":sum(v["linked_publications"]>0 for v in counts.values()),"failures":d["failures"],
        "limitations":"Mapped issuer groups by exchange tags; eight pilot classifiers, other tagged items context or unverified disclosure watch; counts only; no event verification or deduplication across publications about one event."}

def disclosures(baseline):
    # Only previously reachable indexes; no repeated polling of blocked hosts.
    targets=("NVTK","MTSS","PLZL","YDEX","X5")
    periods={p["ticker"]:p["report_period_end"] for p in baseline["profiles"]}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda t:scan(t,SOURCES[t],periods[t]),targets))
    rows=[]
    for r in results:
        candidates=[x for x in r["candidates"] if x["kind"]=="document_link" and "2026" in x["year_tokens"]]
        rows.append({"ticker":r["ticker"],"status":r["status"],"index_url":r["index_url"],"observed_at":r["observed_at"],
            "candidate_count":len(candidates),"candidate_links":candidates[:5],"html_sha256":r.get("html_sha256"),
            "http_error":r.get("http_error"),"error_type":r.get("error_type"),"verified_new_report":False})
    return {"status":"complete" if all(r["status"]=="index_observed" for r in rows) else "partial",
        "rows":rows,"limitations":"Year tokens in links do not establish period or identity; five indexes only."}

def attempt(fn):
    try: return fn()
    except Exception as e: return {"status":"unavailable","error_type":type(e).__name__}

def main():
    path=Path("portfolio_engine/data/public_research_checkpoint_2026_12_20.json")
    raw=path.read_bytes()
    if sha256(raw.rstrip(b"\n")).hexdigest()!="4e3033d28c8ad06be66028036422803c6e86f8183f12d615abf18411e0dead01":
        raise ValueError("Versioned checkpoint digest mismatch")
    checkpoint=json.loads(raw)
    if checkpoint.get("schema_version")!=1 or checkpoint.get("research_only") is not True or checkpoint.get("trading_enabled") is not False:
        raise ValueError("Invalid checkpoint")
    packet=checkpoint["packet"]; identity=checkpoint["identity"]
    ph=checkpoint["source_sha256"]["market_packet"]; ih=checkpoint["source_sha256"]["identity"]
    ch=sha256(raw).hexdigest()
    baseline,bh=load("portfolio_engine/data/research_baseline_2026_12_19.json")
    if len(packet["rows"])!=len(identity["issuer_groups"]) or not identity["directory_complete"]: raise ValueError("Identity scope")
    groups={g["issuer_key"]:g["tickers"] for g in identity["issuer_groups"]}
    if len(groups)!=len(identity["issuer_groups"]) or groups!={r["issuer_key"]:r["tickers"] for r in packet["rows"]}: raise ValueError("Issuer lineage")
    now=datetime.now(timezone.utc)
    sources={"listing":attempt(lambda:listing(identity)),"macro":attempt(lambda:macro(baseline,now)),
      "news":attempt(lambda:news(identity["issuer_groups"])),"disclosures":attempt(lambda:disclosures(baseline))}
    primary=attempt(primary_cashflow_refresh.build)
    sources["primary_cashflow"]={**primary,"refresh_status":primary["status"],"status":"complete" if primary["status"]=="reverified_unchanged_source_recalculated" else "partial"}
    news_counts=sources["news"].get("coverage",{}) if sources["news"]["status"]=="complete" else {}
    indexed={r["ticker"]:r for r in sources["disclosures"].get("rows",[])}
    rows=[]
    for r in packet["rows"]:
        days=(now.date()-date.fromisoformat(r["period_end"])).days if r["period_end"] else None
        if days is not None and days<0: raise ValueError("Future financial period")
        watch=[t for t in r["tickers"] if (news_counts.get(t,{}).get("reporting_or_operations_candidates",0)+news_counts.get(t,{}).get("tagged_disclosure_watches",0))>0]
        review_topics=sorted({topic for t in r["tickers"] for topic in news_counts.get(t,{}).get("review_topics",[])})
        review_fields=sorted({field for topic in review_topics for field in REVIEW_FIELDS.get(topic,[])})
        links=[t for t in r["tickers"] if indexed.get(t,{}).get("candidate_count",0)>0]
        recalculated=primary.get("model") if primary.get("status")=="reverified_unchanged_source_recalculated" and "MTSS" in r["tickers"] and not sources["listing"].get("universe_requires_reconciliation",True) and r["period_end"]==(primary.get("model") or {}).get("period_end") else None
        rows.append({"issuer_key":r["issuer_key"],"tickers":r["tickers"],"financial_period_end":r["period_end"],"financial_period_age_days":days,
            "financial_update_status":"same_period_source_reverified_recalculated" if recalculated else "not_refreshed","cash_research_recalculated":recalculated,"news_review_topics":review_topics,"financial_fields_to_verify":review_fields,"financial_inputs_changed":False,"news_reporting_watch":watch,"index_document_watch":links,
            "next_research_action":"review_primary_disclosure_candidate" if watch or links or review_fields else r["next_research_action"],
            "cash_model_available":r["cash_research"] is not None,"conditional_equity_model_available":r["conditional_equity_research"] is not None,
            "fair_value":None,"investment_signal":None})
    complete=all(x["status"]=="complete" for x in sources.values())
    out={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),
      "status":"complete_within_limited_source_scope" if complete else "partial",
      "source_sha256":{"market_packet":ph,"identity":ih,"baseline":bh,"versioned_checkpoint":ch},"sources":sources,"rows":rows,
      "baseline_counts":packet["counts"],"financial_baseline_updated":False,
      "limitations":["No new financial statement metrics promoted. One primary workbook may be reverified and recalculated for its existing period. Current news and disclosure observations are candidates only.",
       "No live price, liquidity, portfolio allocation or order functionality. Versioned public checkpoint preserves only model availability, original financial dates and research routing; it is not a new financial snapshot.",
       "No new paid services or AI calls. Public output contains aggregate Finam counts only."]}
    Path("current_market_cycle.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    lines=["# Текущий исследовательский цикл","Время наблюдения: "+out["observed_at"],"Статус: "+out["status"],"Финансовая база не заменена.","","| Источник | Статус |","|---|---|"]
    lines += ["| "+k+" | "+v["status"]+" |" for k,v in sources.items()]
    lines += ["","## Официальные макропоказатели","| Показатель | Значение | Единицы | Дата | Изменение к базе |","|---|---:|---|---|---:|"]
    for r in sources["macro"].get("rows",[]): lines.append("| "+" | ".join([r["metric"],r["value"],r["unit"],r["effective_date"],str(r["change_from_dated_baseline"])])+" |")
    lines += ["","## Очередь проверки раскрытий"]
    lines += ["- "+", ".join(r["tickers"])+": проверить первичное раскрытие" for r in rows if r["news_reporting_watch"] or r["index_document_watch"]]
    lines += ["","## Финансовые показатели для проверки"]
    lines += ["- "+", ".join(r["tickers"])+": "+", ".join(r["financial_fields_to_verify"]) for r in rows if r["financial_fields_to_verify"]]
    lines += ["","## Перепроверка первичной денежной модели (МТС)", "Статус: "+primary["status"]]
    model=primary.get("model")
    if model:
        lines += ["Период: "+model["period_end"],"Денежный остаток: "+model["current_residual"]+" "+model["unit"],"Сопоставимый период: "+model["prior_residual"]+" "+model["unit"],"Определение: "+model["cash_definition"],"Это не FCFE и не справедливая стоимость."]
    lines += ["","Список акций: "+str(sources["listing"].get("shares","недоступен")),"","## Ограничения"]+["- "+v for v in out["limitations"]]
    Path("current_market_cycle.md").write_text("\n".join(lines)+"\n")
    print("CURRENT_CYCLE",out["status"],len(rows),json.dumps({k:v["status"] for k,v in sources.items()}),flush=True)
    print("CURRENT_CYCLE_NEWS",json.dumps({"covered":len(news_counts),"linked":sources["news"].get("groups_with_linked_publications",0)}),flush=True)
    print("CURRENT_CYCLE_PRIMARY_CASH",primary["status"],sum(r["cash_research_recalculated"] is not None for r in rows),flush=True)
    if primary.get("model"): print("CURRENT_CYCLE_PRIMARY_CASH_RESULT",json.dumps({k:primary["model"][k] for k in ("ticker","period_end","unit","current_residual","prior_residual","change")}),flush=True)
    print("CURRENT_CYCLE_FINANCIAL_REVIEW",sum(bool(r["financial_fields_to_verify"]) for r in rows),flush=True)
    print("CURRENT_CYCLE_WATCH",sum(bool(r["news_reporting_watch"] or r["index_document_watch"]) for r in rows),flush=True)
    print("CURRENT_CYCLE_LISTING",json.dumps(sources["listing"]),flush=True)
    if not complete: raise SystemExit("Partial current source coverage; inspect research artifact")
if __name__=="__main__": main()
