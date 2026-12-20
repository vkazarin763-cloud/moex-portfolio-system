"""Bounded read-only discovery of current financial filings via issuer INN."""
import json,re,time
from collections import Counter
from datetime import datetime,timezone,date
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from portfolio_engine.data.issuer_disclosure_inventory import fetch
from portfolio_engine.fundamentals.disclosure_ru import DisclosureRuClient,parse_issuer_index,DisclosureIssuerNotFoundError,OFFICIAL_HOSTS
from portfolio_engine.fundamentals.issuer_mapping import _valid_inn

FINANCIAL=re.compile(r"бухгалтерск.{0,30}отчетност|финансов.{0,30}отчетност|консолидирован|мсфо|рсбу",re.I)
EXCLUDE=re.compile(r"политик|утверждени|аудиторск.{0,20}заключени|изменени.{0,20}устав",re.I)
MAX_BATCH=20

def scan(group,now):
    inn=group["issuer_key"].split(":",1)[1]
    if not _valid_inn(inn): raise ValueError("Invalid issuer key")
    url=DisclosureRuClient.issuer_url(inn)
    out={"issuer_key":group["issuer_key"],"tickers":group["tickers"],"index_url":url,"status":"unavailable","documents":[]}
    try:
        final,raw,html=fetch(url,OFFICIAL_HOSTS)
        if urlsplit(final).path.rstrip("/")!=urlsplit(url).path.rstrip("/"):
            out["status"]="identity_redirect_mismatch"
            return out
        out["index_sha256"]=sha256(raw).hexdigest()
        docs=parse_issuer_index(html,final)
        out["issuer_names"]=sorted({d.issuer_name for d in docs if d.issuer_name})
        candidates={}
        for d in docs:
            topic=(d.section+" "+d.title).lower().replace("ё","е")
            p=urlsplit(d.document_url)
            if (not FINANCIAL.search(topic) or EXCLUDE.search(topic) or d.published_on.year<now.year-1 or
                d.published_on>now or p.scheme!="https" or p.hostname not in OFFICIAL_HOSTS or p.username or p.password or p.port not in (None,443)):
                continue
            candidates[(d.document_url,d.title,d.published_on.isoformat())]={"title":d.title,"section":d.section,"url":d.document_url,"published_on":d.published_on.isoformat(),"period_end":None,"status":"candidate_not_verified"}
        out["documents"]=sorted(candidates.values(),key=lambda d:(d["published_on"],d["url"]),reverse=True)[:30]
        out["status"]="candidates_found" if out["documents"] else "no_recent_candidates"
    except DisclosureIssuerNotFoundError:
        out["status"]="issuer_not_found"
    except Exception as e:
        out["error_type"]=type(e).__name__
        if isinstance(e,RuntimeError) and re.fullmatch(r"HTTP [0-9]{3}",str(e)):
            out["http_error"]=str(e)
    return out

def main():
    raw=Path("issuer_identity_candidates.json").read_bytes()
    source=json.loads(raw)
    if source.get("research_only") is not True or source.get("trading_enabled") is not False or source.get("directory_complete") is not True:
        raise ValueError("Complete research identity inventory required")
    groups=source["issuer_groups"]
    instruments={r["secid"]:r for r in source["instruments"]}
    if not groups or len({g["issuer_key"] for g in groups})!=len(groups):
        raise ValueError("Missing or duplicate issuer groups")
    def priority(g): return (min(instruments[t]["listlevel"] for t in g["tickers"]),g["issuer_key"])
    ordered=sorted(groups,key=priority)
    now=datetime.now(timezone.utc)
    rows=[]
    for group in ordered[:MAX_BATCH]:
        result=scan(group,now.date())
        rows.append(result)
        print("DISCLOSURE_DISCOVERY",result["issuer_key"],",".join(result["tickers"]),result["status"],len(result["documents"]),result.get("http_error",""),flush=True)
        if result.get("http_error") in ("HTTP 429","HTTP 403"):
            break
        time.sleep(0.5)
    done={r["issuer_key"] for r in rows}
    out={"research_only":True,"trading_enabled":False,"observed_at":now.isoformat(),
         "identity_artifact_sha256":sha256(raw).hexdigest(),"issuer_count":len(groups),"attempted":len(rows),
         "rows":rows,"deferred":[g["issuer_key"] for g in ordered if g["issuer_key"] not in done],
         "limitations":["Candidate links only; INN path does not independently verify identity or document contents.",
         "Date of publication is not reporting period. No report values promoted. No documents downloaded.",
         "Bounded pilot prioritized by listing level; no retry on access or rate-limit errors."]}
    Path("mass_disclosure_candidates.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print("MASS_DISCLOSURE_COVERAGE",len(groups),len(rows),sum(bool(r["documents"]) for r in rows),sum(len(r["documents"]) for r in rows),json.dumps(dict(Counter(r["status"] for r in rows))),flush=True)
if __name__=="__main__":
    main()
