"""Assemble a read-only refresh without promoting news candidates to facts."""
import json
from pathlib import Path
from datetime import datetime, timezone
from decimal import Decimal
from collections import Counter
import os

ISSUERS={"MTSS","NVTK","PHOR","PLZL","YDEX","SBER","X5","GMKN"}
CLASSES=ISSUERS|{"SBERP"}
MACRO={"USD_RUB_official","EUR_RUB_official","CNY_RUB_official","key_rate","gold","silver","platinum","palladium"}

def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Non-research input")
    return d

def main():
    now=datetime.now(timezone.utc)
    base=load("baseline/issuer_research_brief.json")
    steps={k:os.environ.get(k.upper()+"_OUTCOME","missing") for k in ("market","macro","news")}
    inputs={}
    failures=[]
    for key,path in (("market","issuer_market_snapshot.json"),("macro","cbr_macro_snapshot.json"),("news","issuer_current_news.json")):
        try: inputs[key]=load(path)
        except (OSError,ValueError) as e:
            inputs[key]=None
            failures.append({"source":key,"type":type(e).__name__})
        if steps[key]!="success":
            failures.append({"source":key,"type":"collector_"+steps[key]})
    profiles={p["ticker"]:p for p in base["profiles"]}
    if set(profiles)!=ISSUERS or len(base["profiles"])!=len(ISSUERS):
        raise ValueError("Invalid baseline universe")
    market=inputs["market"]
    macro=inputs["macro"]
    news=inputs["news"]
    by_class={}
    if market:
        by_class={r["ticker"]:r for r in market["rows"]}
        if set(by_class)!=CLASSES or len(by_class)!=len(market["rows"]) or any(r["errors"] for r in market["rows"]):
            failures.append({"source":"market","type":"incomplete_or_invalid_coverage"})
    if macro and (not macro["complete"] or macro["errors"] or {r["metric"] for r in macro["rows"]}!=MACRO or len(macro["rows"])!=len(MACRO)):
        failures.append({"source":"macro","type":"incomplete_or_invalid_coverage"})
    if news and (not news["complete"] or news["failures"] or set(news["coverage"])!=ISSUERS):
        failures.append({"source":"news","type":"incomplete_or_invalid_coverage"})
    known=set()
    for p in profiles.values():
        for e in p["corporate_events"]:
            for x in (e,e.get("current_news_confirmation",{})):
                if "identity" in x: known.add((p["ticker"],tuple(x["identity"])))
    links=[]
    if news:
        for r in news["links"]:
            if not r["eligible_for_human_review"]: continue
            k=(r["ticker"],tuple(r["identity"]))
            if k in known: state="archived_identity_match_primary_verification_pending"
            elif r["ticker"]=="SBER" and "сбербанк киб" in r["title"].casefold():
                state="excluded_distinct_legal_issuer"
            else: state="unverified_candidate"
            links.append({**r,"review_status":state})
    # Discover possible reporting updates from the same news snapshot, without
    # accepting headlines as filings or silently changing the financial baseline.
    reporting_complete=bool(news and steps["news"]=="success" and news.get("complete") is True
                            and not news.get("failures") and not any(x["source"]=="news" for x in failures))
    reporting_watch=[]
    if reporting_complete:
        seen_reporting=set()
        for r in news["links"]:
            if r.get("title_mentions")!=[r["ticker"]] or r["ticker"] not in profiles:
                continue
            topics=set(r.get("title_topics",[]))
            kinds=sorted(topics & {"reporting","operations"})
            if not kinds or not r.get("eligible_for_human_review"):
                continue
            k=(r["ticker"],tuple(r["identity"]))
            if k in seen_reporting: continue
            if r["ticker"]=="SBER" and "сбербанк киб" in r["title"].casefold(): continue
            seen_reporting.add(k)
            reporting_watch.append({"ticker":r["ticker"],"identity":r["identity"],"title":r["title"],
                "published_at":r["published_at"],"topics":kinds,
                "baseline_period_end":profiles[r["ticker"]]["report_period_end"],
                "status":"primary_disclosure_required","financial_baseline_updated":False})
    report=[]
    for t,p in sorted(profiles.items()):
        classes=sorted([r for r in by_class.values() if r.get("issuer")==t],key=lambda r:r["ticker"])
        snapshots=[]
        for r in classes:
            quote=r.get("quote")
            c=r.get("share_class",{})
            valid=not r.get("errors") and bool(c.get("finam_isin_confirmed")) and quote is not None
            if valid:
                age=(now-datetime.fromisoformat(quote["timestamp"])).total_seconds()
                status="recent_at_collection" if 0<=quote["age_seconds"]<=300 else "older_last_trade"
                if age<0: status="invalid_future_timestamp"; valid=False
            else:
                status="invalid_or_unavailable"
                age=None
            snapshots.append({"ticker":r["ticker"],"status":status,"age_seconds_at_report":int(age) if age is not None else None,
                              "market_evidence":r,"issued_value_rub":str(Decimal(quote["last"])*Decimal(c["ISSUESIZE"])) if valid else None})
        report.append({"ticker":t,"baseline_financial_and_verified_event_evidence":p,
                       "archived_event_verification_status":"primary_verification_pending",
                       "baseline_as_of":base["as_of"],"market_refresh":snapshots,
                       "news_candidates":[r for r in links if r["ticker"]==t]})
    result={"research_only":True,"trading_enabled":False,"observed_at":now.isoformat(),
            "baseline_run":50507016995,"baseline_as_of":base["as_of"],
            "collectors":steps,"collection_complete":not failures,"failures":failures,
            "profiles":report,"macro_refresh":macro,"news_collection_metadata":{k:news[k] for k in ("start","end","unique_publications_seen","coverage")} if news else None,
            "news_review_counts":dict(Counter(r["review_status"] for r in links)),
            "reporting_watch":{"coverage_complete":reporting_complete,"candidates":reporting_watch,
                "scope":"Finam issuer-specific candidate headlines in the collected seven-day window; not a complete disclosure search."},
            "limitations":["Legacy baseline_financial_and_verified_event_evidence field is retained for compatibility; archived event claims are not independently verified. Exact identity is not event verification.",
                "Fresh market values do not automatically replace baseline TTM proxies. Issued value is not verified capitalization.",
                "Older last trades may occur outside sessions; no executable price or order instructions.",
                "Unverified news is not a fact or a trading signal. No AI, backtesting, orders or portfolio changes."]}
    Path("issuer_information_refresh.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Issuer information refresh", "Observed: "+result["observed_at"],
           "Dated financial and archived event-claim baseline: "+base["as_of"],
           "Collectors: "+json.dumps(steps), "Collection complete: "+str(result["collection_complete"]),
           "| Issuer | Share classes | Recent at collection | Unverified news |","|---|---:|---:|---:|"]
    for p in report:
        n=sum(r["status"]=="recent_at_collection" for r in p["market_refresh"])
        u=sum(r["review_status"] in {"unverified_candidate","archived_identity_match_primary_verification_pending"} for r in p["news_candidates"])
        lines.append("| "+p["ticker"]+" | "+str(len(p["market_refresh"]))+" | "+str(n)+" | "+str(u)+" |")
        print("REFRESH_PROFILE",p["ticker"],len(p["market_refresh"]),n,u)
    lines += ["","Macro metrics: "+str(len(macro["rows"]) if macro else 0),
              "News review: "+json.dumps(result["news_review_counts"]),
              "Reporting watch complete within news scope: "+str(reporting_complete),
              "Potential new reporting disclosures: "+str(len(reporting_watch)), "Failures: "+json.dumps(failures),
              "","## Limitations"]+["- "+v for v in result["limitations"]]
    Path("issuer_information_refresh.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("REPORTING_WATCH",reporting_complete,len(reporting_watch))
    print("REFRESH_COVERAGE",len(report),len(by_class),len(macro["rows"]) if macro else 0,len(links),json.dumps(failures))
    if failures: raise SystemExit("Partial refresh; inspect saved evidence")

if __name__=="__main__":
    main()
