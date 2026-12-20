"""Read-only Finam overview coverage. Never persist full authorized provider payloads."""
import json,os,urllib.request,urllib.error,re,time
from datetime import datetime,timezone
from collections import Counter
from pathlib import Path
from hashlib import sha256
from urllib.parse import urlsplit

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
def call(route,payload):
    key=os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    headers={"apikey":key,"Content-Type":"application/json"}
    if not key.startswith("sb_secret_"): headers["Authorization"]="Bearer "+key
    req=urllib.request.Request("https://hbvyrznthzpstutcriuw.supabase.co/functions/v1/finam-oauth/"+route,
        data=json.dumps(payload).encode(),headers=headers)
    with urllib.request.urlopen(req,timeout=100) as r:
        raw=r.read(5000001)
        if len(raw)>5000000: raise ValueError("Response limit")
        return json.loads(raw)
def populated(x):
    return x is not None and x!="" and x!=[] and x!={}
def date_meta(x):
    return x if isinstance(x,str) and re.fullmatch(r"20\d\d-\d\d-\d\d(?:[T ][0-9:.+Z-]{1,30})?",x) else None
def structure(x,depth=0):
    if depth>=3: return type(x).__name__
    if isinstance(x,dict):
        return {k:structure(v,depth+1) for k,v in list(x.items())[:40] if isinstance(k,str) and re.fullmatch(r"[a-zA-Z0-9_]{1,60}",k)}
    if isinstance(x,list): return {"count":len(x),"sample_schema":structure(x[0],depth+1) if x else None}
    return type(x).__name__
def summarize(t,d):
    row={"ticker":t,"status":"invalid_overview"}
    if not isinstance(d,dict) or d.get("error") is not None: return row
    if d.get("slug")!="MOEX:"+t or d.get("ticker")!=t:
        row["status"]="identity_mismatch"
        return row
    available=d.get("available")
    row.update(status="identity_matched",available=available if type(available) is bool else None,
      available_type=type(available).__name__,as_of=date_meta(d.get("as_of")),last_update=date_meta(d.get("last_update")),
      field_presence={k:populated(d.get(k)) for k in ("description","ai_target","ai_change","description_360","reports","news_factors")},
      reports_schema=structure(d.get("reports")),news_schema=structure(d.get("news_factors")))
    if available is False: row["status"]="provider_unavailable"
    elif available is True and populated(d.get("reports")): row["status"]="reports_present_unverified"
    return row
def extract(x):
    try:
        result=x["result"]
        if result.get("isError"): return None
        parts=[p["text"] for p in result["content"] if p.get("type")=="text"]
        return json.loads("\n".join(parts))
    except (KeyError,TypeError,ValueError,IndexError): return None
def main():
    urllib.request.install_opener(urllib.request.build_opener(NoRedirect()))
    prior=json.loads(Path("finam_fundamental_overview_pilot.json").read_bytes())
    identity=Path("issuer_identity_candidates.json").read_bytes()
    queue=json.loads(Path("ifrs_source_queue.json").read_bytes())
    if queue["identity_sha256"]!=sha256(identity).hexdigest(): raise ValueError("Snapshot mismatch")
    if any(d.get("research_only") is not True or d.get("trading_enabled") is not False for d in (prior,queue)):
        raise ValueError("Nonresearch input")
    rows=[summarize(r["ticker"],r.get("overview")) for r in prior["rows"]]
    for row in rows: print("FINAM_OVERVIEW_META",json.dumps(row,ensure_ascii=False),flush=True)
    # Expand only if actual report content, availability and exact ticker identity are confirmed.
    if any(r["status"]=="reports_present_unverified" for r in rows):
        status=call("refresh-research",dict(client_id=os.environ["FINAM_MCP_CLIENT_ID"],client_secret=os.environ["FINAM_MCP_CLIENT_SECRET"],force=False))["status"]
        if status not in ("refreshed","still_valid"): raise ValueError("Authorization unavailable")
        instruments={r["secid"]:r for r in json.loads(identity)["instruments"]}
        done={r["ticker"] for r in rows}
        pending=sorted((r for r in queue["rows"] if r["ras_status"]!="reports_found" and not done.intersection(r["tickers"])),key=lambda r:(min(instruments[t]["listlevel"] for t in r["tickers"]),r["issuer_key"]))
        ids=[min(g["tickers"],key=lambda t:(instruments[t]["listlevel"],len(t),t)) for g in pending[:12]]
        for start in range(0,len(ids),3):
            batch=ids[start:start+3]
            try:
                result=call("research-overview",{"identifiers":batch})
            except urllib.error.HTTPError as e:
                print("FINAM_OVERVIEW_STOP_HTTP",e.code,flush=True)
                break
            if sorted(x["identifier"] for x in result["results"])!=sorted(batch): raise ValueError("Batch mismatch")
            new=[summarize(x["identifier"],extract(x)) for x in result["results"]]
            rows.extend(new)
            for row in new: print("FINAM_OVERVIEW_META",json.dumps(row,ensure_ascii=False),flush=True)
            if not any(r["status"]=="reports_present_unverified" for r in new): break
            time.sleep(2)
    out={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),"rows":rows,
        "limitations":["Metadata only; no provider content, target prices, URLs, financial values or reports persisted.","Availability and content presence are not proof of accurate or current group financial statements."]}
    Path("finam_overview_coverage.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("FINAM_OVERVIEW_META_COVERAGE",len(rows),json.dumps(dict(Counter(r["status"] for r in rows))),flush=True)
if __name__=="__main__": main()
