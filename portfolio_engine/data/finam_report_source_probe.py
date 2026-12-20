"""Use Finam report links as leads; verify transport only on independently known issuer hosts."""
import json,re,time,os
from collections import Counter
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit,urljoin
import urllib.request,urllib.error
import requests
from portfolio_engine.data.finam_overview_coverage import call,extract,NoRedirect,date_meta,populated

HOSTS={
 "SBER":{"sberbank.com","www.sberbank.com"},
 "BSPB":{"bspb.ru","www.bspb.ru","cdn.bspb.ru"},
 "ALRS":{"alrosa.ru","www.alrosa.ru"},
 "NVTK":{"novatek.ru","www.novatek.ru"},
 "RUAL":{"rusal.ru","www.rusal.ru"},
 "HYDR":{"rushydro.ru","www.rushydro.ru"},
}
MAX_BYTES=25_000_000

def safe(url,hosts):
    if not isinstance(url,str) or len(url)>2500: return False
    try:
        p=urlsplit(url)
        return p.scheme=="https" and p.hostname in hosts and not p.username and not p.password and p.port in (None,443)
    except ValueError: return False

def probe(url,hosts):
    try:
        with requests.Session() as s:
            for _ in range(4):
                if not safe(url,hosts): return {"status":"redirect_outside_allowlist"}
                with s.get(url,timeout=(8,20),stream=True,allow_redirects=False,headers={"Accept":"application/pdf,text/html","User-Agent":"IssuerDisclosureResearch/1.0"}) as r:
                    if r.status_code in (301,302,303,307,308):
                        url=urljoin(url,r.headers.get("Location","")); continue
                    if r.status_code!=200: return {"status":"http_unavailable","http":r.status_code}
                    mime=r.headers.get("Content-Type","").split(";")[0].strip().lower()
                    if mime not in ("application/pdf","application/octet-stream","text/html","application/xhtml+xml"): return {"status":"unsupported_media"}
                    h=sha256(); size=0; prefix=b""
                    for chunk in r.iter_content(65536):
                        size+=len(chunk)
                        if size>MAX_BYTES: return {"status":"size_limit"}
                        if len(prefix)<1024: prefix=(prefix+chunk)[:1024]
                        h.update(chunk)
                    if b"%PDF-" in prefix[:1024]: kind="pdf_retrieved"
                    elif mime in ("text/html","application/xhtml+xml"): kind="html_retrieved"
                    else: kind="unrecognized_body"
                    return {"status":kind,"bytes":size,"sha256":h.hexdigest()}
        return {"status":"redirect_limit"}
    except (requests.RequestException,ValueError) as e:
        return {"status":"unavailable","error_type":type(e).__name__}

def review(t,d):
    row={"ticker":t,"status":"invalid_overview","verified_report":False}
    if not isinstance(d,dict) or d.get("error") is not None or d.get("slug")!="MOEX:"+t or d.get("ticker")!=t or d.get("available") is not True: return row
    report=d.get("reports")
    row["as_of"]=date_meta(d.get("as_of"))
    if not isinstance(report,dict) or report.get("available") is not True:
        row["status"]="report_unavailable"; return row
    row["report_date"]=date_meta(report.get("report_date"))
    row["summary_present"]=populated(report.get("summary"))
    row["links"]={}
    for field in ("financial_report_url","press_release_url"):
        u=report.get(field)
        if not isinstance(u,str) or not u.strip():
            row["links"][field]={"status":"missing"}; continue
        if not safe(u,HOSTS.get(t,set())):
            # Unknown or unapproved hosts are never contacted, even if supplied by provider.
            row["links"][field]={"status":"unapproved_destination"}; continue
        row["links"][field]=probe(u,HOSTS[t])
    row["status"]="report_candidate"
    return row

def main():
    urllib.request.install_opener(urllib.request.build_opener(NoRedirect()))
    raw=Path("issuer_identity_candidates.json").read_bytes()
    queue=json.loads(Path("ifrs_source_queue.json").read_bytes())
    if queue.get("research_only") is not True or queue.get("trading_enabled") is not False or queue["identity_sha256"]!=sha256(raw).hexdigest(): raise ValueError("Invalid snapshot")
    inv={x["secid"]:x for x in json.loads(raw)["instruments"]}
    groups=sorted((r for r in queue["rows"] if r["ras_status"]!="reports_found"),key=lambda r:(min(inv[t]["listlevel"] for t in r["tickers"]),r["issuer_key"]))
    ids=list(HOSTS)
    for g in groups:
        if set(g["tickers"]).intersection(ids): continue
        ids.append(min(g["tickers"],key=lambda t:(inv[t]["listlevel"],len(t),t)))
        if len(ids)>=30: break
    status=call("refresh-research",dict(client_id=os.environ["FINAM_MCP_CLIENT_ID"],client_secret=os.environ["FINAM_MCP_CLIENT_SECRET"],force=False))["status"]
    if status not in ("refreshed","still_valid"): raise ValueError("Authorization unavailable")
    rows=[]
    for start in range(0,len(ids),3):
        batch=ids[start:start+3]
        try: b=call("research-overview",{"identifiers":batch})
        except urllib.error.HTTPError as e:
            print("FINAM_SOURCE_STOP_HTTP",e.code,flush=True); break
        if sorted(x["identifier"] for x in b["results"])!=sorted(batch): raise ValueError("Batch mismatch")
        new=[review(x["identifier"],extract(x)) for x in b["results"]]
        rows.extend(new)
        for r in new: print("FINAM_SOURCE_META",json.dumps(r,ensure_ascii=False),flush=True)
        if not any(r["status"]=="report_candidate" for r in new): break
        time.sleep(2)
    out={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),"identity_sha256":sha256(raw).hexdigest(),"rows":rows,
        "limitations":["No raw provider content, URLs, financial values or source documents persisted in public artifact.",
        "PDF/HTML transport success only; financial report identity, reporting basis, period and values still unverified.",
        "Only independently established issuer hosts contacted; other destinations deferred."]}
    Path("finam_report_source_probe.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("FINAM_SOURCE_COVERAGE",len(rows),json.dumps(dict(Counter(r["status"] for r in rows))),json.dumps(dict(Counter(v["status"] for r in rows for v in r.get("links",{}).values()))),flush=True)
if __name__=="__main__": main()
