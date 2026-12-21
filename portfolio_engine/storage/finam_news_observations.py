"""Append-only research observations; no trading side effects."""
import hashlib
import json
import os
import requests
from portfolio_engine.data.news_issuer_candidates import headline_candidates, inventory_aliases, inventory_candidates, event_candidates

def save_observations(events, shares, start, end):
    universe={x["secid"] for x in shares}
    aliases=inventory_aliases(shares)
    rows=[]
    run=int(os.environ["GITHUB_RUN_ID"])
    for e in events:
        if not e.source or (not e.deleted and (e.published_at is None or not start<=e.published_at<=end)):
            raise ValueError("Invalid source or publication window")
        text=e.title+" "+e.text
        matched={s.split("@")[0] for s in e.symbols if s.endswith("@MISX") and s.split("@")[0] in universe} if not e.deleted else set()
        candidates=(headline_candidates(text,universe)|inventory_candidates(text,aliases)) if not e.deleted and not e.symbols else set()
        row=dict(source=e.source,news_id=str(e.news_id),version=str(e.version),published_at=e.published_at.isoformat() if e.published_at else None,received_at=e.received_at.isoformat() if e.received_at else None,title=e.title,body=e.text,url=e.url,deleted=e.deleted,provider_symbols=sorted(e.symbols))
        row["content_sha256"]=hashlib.sha256(json.dumps(row,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        row.update(source_run_id=run,matched_tickers=sorted(matched),candidate_tickers=sorted(candidates),event_candidates=sorted(event_candidates(text)) if not e.deleted else [])
        rows.append(row)
    if not rows: raise ValueError("No observations")
    url=os.environ["SUPABASE_URL"].rstrip("/")
    if url!="https://hbvyrznthzpstutcriuw.supabase.co": raise ValueError("Unexpected database")
    key=os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    headers={"apikey":key,"Authorization":"Bearer "+key}
    endpoint=url+"/rest/v1/ls_finam_news_observations"
    fields="source,news_id,version,content_sha256"
    def identity(row): return tuple(row[k] for k in fields.split(","))
    for i in range(0,len(rows),50):
        response=requests.post(endpoint,json=rows[i:i+50],headers={**headers,"Prefer":"resolution=ignore-duplicates,return=minimal"},timeout=45,allow_redirects=False)
        if response.status_code not in (200,201,204): raise RuntimeError("News insert HTTP "+str(response.status_code))
    actual=[]
    for offset in range(0,len(rows)+100,100):
        response=requests.get(endpoint,params={"source_run_id":"eq."+str(run),"select":fields,"order":"source,news_id,version,content_sha256","limit":100,"offset":offset},headers=headers,timeout=45,allow_redirects=False)
        if response.status_code!=200: raise RuntimeError("News readback HTTP "+str(response.status_code))
        batch=response.json()
        actual.extend(batch)
        if len(batch)<100: break
    if len(actual)!=len(rows) or {identity(x) for x in actual}!={identity(x) for x in rows}: raise ValueError("News readback mismatch")
    print("FINAM_NEWS_DB_CONFIRMED",len(actual))
