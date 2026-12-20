"""Current public news evidence for eight issuers. Read-only, no AI calls."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import re
from portfolio_engine.execution.finam_readonly import FinamReadOnlyClient
from portfolio_engine.data import finam_news_evidence as ev

# Keep the original pilot classifier and its regression fixtures unchanged.
ALIASES = {**ev.ALIASES,
    "SBER": r"(?<!\w)(?:сбербанк\w*|сбер(?:а|у|ом|е)?|sberp?)(?!\w)",
    "X5": r"(?<!\w)(?:x5|х5|икс\s*5|x5\s*group)(?!\w)",
    "GMKN": r"(?<!\w)(?:норникел\w*|норильск\w*\s+никел\w*|gmkn)(?!\w)"}
OTHER = re.compile(r"(?<!\w)(?:лукойл\w*|lkoh|газпром\w*|gazp|втб|vtbr|займер\w*|zaym)(?!\w)",re.I)
TOPICS = {**ev.TOPICS,"operations":r"производств|объ[её]м\w*\s+продаж|операционн\w+\s+результат","budget":r"бюджет|капитальн\w+\s+затрат"}
AMBIGUOUS = {**ev.SUBSIDIARY_AMBIGUITY,"SBER":re.compile(r"сбер[\s-]*банк\s+страхован|сбер[\s-]*страхован|сбер[\s-]*лизинг",re.I)}

def mentions(s):
    return sorted(t for t,p in ALIASES.items() if re.search(p,s,re.I))

def topics(s):
    return sorted(t for t,p in TOPICS.items() if re.search(p,s,re.I))

def classify(t, title, body, source, blocked):
    names=mentions(title); labels=topics(title)
    spans=[]
    for s in ev.segments(body):
        sn=mentions(s["text"]); st=topics(s["text"])
        if t in sn and st:
            spans.append({**s,"topics":st,"multiple_issuers":len(sn)>1 or bool(OTHER.search(s["text"])),
                          "commentary":bool(ev.COMMENTARY.search(s["text"]))})
    direct=names==[t] and bool(labels) and not OTHER.search(title)
    ambiguous=t in AMBIGUOUS and bool(AMBIGUOUS[t].search(title))
    if blocked: state="provider_moderation_deferred"
    elif ambiguous or ev.COMMENTARY.search(title) or ev.HEADLINE_CONTEXT.search(title) or len(names)>1 or OTHER.search(title):
        state="context_only"
    elif direct and source=="depositary": state="corporate_notice_candidate"
    elif direct and ev.GUIDANCE.search(title): state="issuer_guidance_candidate"
    elif direct and ev.REPORTED_ACTION.search(title) and any(not s["multiple_issuers"] and not s["commentary"] for s in spans):
        state="issuer_event_candidate"
    elif spans or t in names: state="context_only"
    else: state="insufficient_evidence"
    return {"ticker":t,"state":state,"title_topics":labels,"title_mentions":names,"evidence_spans":spans,
            "event_verified":False,"economic_effect_verified":False,
            "eligible_for_human_review":state in {"corporate_notice_candidate","issuer_event_candidate","issuer_guidance_candidate"}}

def build(issuer_groups=None):
    mapping={t:g['issuer_key'] for g in (issuer_groups or []) for t in g['tickers']}
    representatives={g['issuer_key']:next((t for t in g['tickers'] if t in ALIASES),g['tickers'][0]) for g in (issuer_groups or [])}
    extra=set(representatives.values())-set(ALIASES)
    previous=json.loads(Path("previous/news_review.json").read_text())
    if previous.get("research_only") is not True: raise ValueError("Invalid moderation reference")
    # Block the publication identity, including later versions, from candidate review.
    blocked={(r["source"],r["news_id"]) for r in previous["results"]
             if any(f.get("stage")=="Provider moderation" for f in r.get("failures",[]))}
    client=FinamReadOnlyClient.from_env()
    client.authenticate()
    end=datetime.now(timezone.utc); start=end-timedelta(days=7)
    latest={}; failures=[]
    for day in range(7):
        stop=end-timedelta(days=day)
        try:
            events=client.get_all_news_history(stop-timedelta(days=1),stop,max_pages=20)
            for e in events:
                k=(e.source,e.news_id)
                if k not in latest or e.version>latest[k].version: latest[k]=e
            print("CURRENT_NEWS_WINDOW",day,len(events),flush=True)
        except Exception as e:
            failures.append({"window":day,"error_type":type(e).__name__})
            break
    docs=[]; links=[]; coverage=Counter(); moderation_excluded=0
    for e in latest.values():
        if e.deleted or not e.published_at or not start<=e.published_at<=end: continue
        if (e.source,e.news_id) in blocked:
            moderation_excluded+=1
            continue
        title=ev.normalize(e.title or ""); body=ev.normalize(e.text or "")
        tagged={t for t in ALIASES if t+"@MISX" in e.symbols or (t=="SBER" and "SBERP@MISX" in e.symbols)}
        matched=set(mentions(title))|tagged
        group_tags={mapping[s[:-5]] for s in e.symbols if s.endswith('@MISX') and s[:-5] in mapping}
        matched.update(representatives[k] for k in group_tags)
        # Keep relevant headlines or explicitly tagged items, not broad body-only matches.
        if not matched or not topics(title): continue
        ident=[e.source,e.news_id,e.version,ev.digest(e.text or "")]
        docs.append({"identity":ident,"title":title,"published_at":e.published_at.isoformat(),
                     "normalized_body_sha256":ev.digest(body),"body":body})
        for t in sorted(matched):
            if t in ALIASES:
                result=classify(t,title,body,e.source,(e.source,e.news_id) in blocked)
                if len(group_tags)>1:
                    result.update(state="context_only",eligible_for_human_review=False)
            else:
                result={"ticker":t,"state":"provider_moderation_deferred" if (e.source,e.news_id) in blocked else "tagged_context_only","title_topics":topics(title),"title_mentions":[],"evidence_spans":[],"event_verified":False,"economic_effect_verified":False,"eligible_for_human_review":False}
            if not (e.source,e.news_id) in blocked and len(group_tags)==1 and len(matched)==1 and result['state']=='tagged_context_only' and not ev.COMMENTARY.search(title) and not ev.HEADLINE_CONTEXT.search(title) and (ev.REPORTED_ACTION.search(title) or ev.GUIDANCE.search(title)):
                result['state']='tagged_disclosure_watch'
            links.append({"identity":ident,"title":title,"published_at":e.published_at.isoformat(),**result})
            coverage[t]+=1
    return {"research_only":True,"trading_enabled":False,"start":start.isoformat(),"end":end.isoformat(),
            "complete":not failures,"failures":failures,"documents":docs,"links":links,
            "unique_publications_seen":len(latest),"moderation_excluded":moderation_excluded,"coverage":{t:coverage[t] for t in sorted(set(ALIASES)|extra)},
            "limitations":["Seven-day current observation window, not a strategy backtest.",
             "Candidates require primary disclosure confirmation. No AI, economic effect, ranking or trading.",
             "Deduplicated source/id/version; multiple publications may describe one event."]}

if __name__=="__main__":
    d=build()
    Path("issuer_current_news.json").write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding="utf-8")
    for t in ALIASES:
        links=[r for r in d["links"] if r["ticker"]==t]
        print("CURRENT_NEWS_COVERAGE",t,len(links),json.dumps(Counter(r["state"] for r in links)))
    for r in d["links"]:
        if r["eligible_for_human_review"]:
            print("CURRENT_NEWS_CANDIDATE",json.dumps({k:r[k] for k in ("ticker","identity","title","published_at","state")},ensure_ascii=False))
    print("CURRENT_NEWS_TOTAL",d["unique_publications_seen"],len(d["documents"]),len(d["links"]))
    if not d["complete"]: raise SystemExit("Incomplete current news window")
