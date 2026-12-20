"""Bounded public GIR BO probe. RAS only; no consolidated metric promotion."""
import json,re,time,math
from collections import Counter
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
import requests

BASE="https://bo.nalog.gov.ru"
MAX_BYTES=12_000_000

def get(session,path,params=None):
    with session.get(BASE+path,params=params,timeout=(8,20),stream=True,allow_redirects=False) as r:
        if r.status_code!=200: raise RuntimeError("HTTP "+str(r.status_code))
        if "json" not in r.headers.get("Content-Type","").lower(): raise ValueError("not_json")
        raw=bytearray()
        for chunk in r.iter_content(65536):
            raw.extend(chunk)
            if len(raw)>MAX_BYTES: raise ValueError("response_too_large")
        return json.loads(raw),sha256(raw).hexdigest()

def clean_inn(v):
    return re.sub(r"</?strong>","",str(v or ""),flags=re.I).strip()

# Explicit form and row identifiers; do not assume thousand-RUB from JSON.
FORM_FIELDS={
    "balance":("0710001",("1100","1200","1300","1400","1500","1600","1700","1250","1410","1510")),
    "financialResult":("0710002",("2110","2120","2100","2200","2300","2400")),
    "fundsMovement":("0710005",("4100","4200","4300","4221")),
}
def extract_fields(c):
    values={}
    for form,(okud,codes) in FORM_FIELDS.items():
        f=c.get(form)
        if not isinstance(f,dict) or str(f.get("okud"))!=okud: continue
        for code in codes:
            for column in ("current","previous"):
                key=column+code
                v=f.get(key)
                if type(v) in (int,float) and math.isfinite(v):
                    values[form+"."+key]=v
    a=values.get("balance.current1600")
    b=values.get("balance.current1700")
    return {"raw_values":values,"unit_status":"unverified_form_unit","currency_status":"unverified_form_currency",
            "balance_check":"unavailable" if a is None or b is None else ("equal" if a==b else "mismatch"),
            "status":"source_candidates_not_promoted"}

def scan(session,group,now):
    inn=group["issuer_key"].split(":",1)[1]
    row={"issuer_key":group["issuer_key"],"tickers":group["tickers"],"status":"unavailable","reports":[]}
    try:
        search,h=get(session,"/advanced-search/organizations/search",{"query":inn,"page":0,"size":20})
        row["search_sha256"]=h
        if not isinstance(search,dict) or not isinstance(search.get("content"),list): raise ValueError("search_schema")
        matches=[x for x in search["content"] if clean_inn(x.get("inn"))==inn]
        if len(matches)!=1:
            row["status"]="no_exact_match" if not matches else "ambiguous_match"
            return row
        x=matches[0]
        oid=x["id"]
        if type(oid) is not int or oid<=0: raise ValueError("invalid_organization_id")
        row.update(organization_id=oid,ogrn=x.get("ogrn"),okved2=x.get("okved2"),name=x.get("shortName"),registry_status=x.get("statusCode"))
        reports,h=get(session,f"/nbo/organizations/{oid}/bfo/")
        row["reports_sha256"]=h
        if not isinstance(reports,list): raise ValueError("reports_schema")
        for p in reports:
            if clean_inn((p.get("organizationInfo") or {}).get("inn"))!=inn: continue
            period=str(p.get("period",""))
            if not re.fullmatch(r"20\d{2}",period) or not now.year-2<=int(period)<=now.year: continue
            for item in p.get("typeCorrections") or []:
                c=item.get("correction") or {}
                if item.get("type")!=12 or c.get("periodType")!=12 or type(c.get("id")) is not int or c["id"]<=0: continue
                forms={k:c[k].get("okud") for k in ("balance","financialResult","fundsMovement") if isinstance(c.get(k),dict)}
                row["reports"].append({"period":period,"correction_id":c["id"],"publication_date":p.get("publishedCorrectionDate"),"correction_number":p.get("publishedCorrectionNumber"),"forms":forms,"basis":"RAS_legal_entity","financial_fields":extract_fields(c),"pdf_url":f"{BASE}/download/bfo/pdf/{oid}?period={period}&detailId={c['id']}"})
        row["status"]="reports_found" if row["reports"] else "no_recent_annual_forms"
    except Exception as e:
        row["error_type"]=type(e).__name__
        if isinstance(e,RuntimeError) and re.fullmatch(r"HTTP \d{3}",str(e)): row["http_error"]=str(e)
    return row

def main():
    raw=Path("issuer_identity_candidates.json").read_bytes()
    source=json.loads(raw)
    if source.get("research_only") is not True or source.get("trading_enabled") is not False or source.get("directory_complete") is not True: raise ValueError("Invalid inventory")
    groups=source["issuer_groups"]
    instruments={r["secid"]:r for r in source["instruments"]}
    ordered=sorted(groups,key=lambda g:(min(instruments[t]["listlevel"] for t in g["tickers"]),g["issuer_key"]))
    rows=[]
    previous=Path("previous/fns_disclosure_probe.json")
    if previous.exists():
        prior=json.loads(previous.read_bytes())
        if (prior.get("research_only") is not True or prior.get("trading_enabled") is not False
            or prior.get("identity_sha256")!=sha256(raw).hexdigest()):
            raise ValueError("Prior inventory mismatch")
        rows=prior["rows"]
        valid={g["issuer_key"]:g["tickers"] for g in groups}
        if len({r["issuer_key"] for r in rows})!=len(rows) or any(valid.get(r["issuer_key"])!=r["tickers"] for r in rows):
            raise ValueError("Prior rows mismatch")
    done={r["issuer_key"] for r in rows}
    pending=[g for g in ordered if g["issuer_key"] not in done]
    previous_count=len(rows)
    now=datetime.now(timezone.utc)
    with requests.Session() as session:
        session.headers.update({"Accept":"application/json","User-Agent":"MOEX-Portfolio-Research/1.0"})
        for group in pending[:40]:
            r=scan(session,group,now)
            r["observed_at"]=datetime.now(timezone.utc).isoformat()
            rows.append(r)
            print("FNS_PROBE",",".join(r["tickers"]),r["status"],len(r["reports"]),r.get("okved2"),r.get("http_error",""),flush=True)
            for report in r["reports"]:
                f=report["financial_fields"]
                print("FNS_METRIC_COVERAGE",",".join(r["tickers"]),report["period"],len(f["raw_values"]),f["balance_check"],flush=True)
            if r.get("http_error") in ("HTTP 401","HTTP 403","HTTP 429"): break
            time.sleep(1)
    out={"research_only":True,"trading_enabled":False,"observed_at":now.isoformat(),"identity_sha256":sha256(raw).hexdigest(),"issuer_count":len(groups),"prior_count":previous_count,"attempted_new":len(rows)-previous_count,"deferred_count":len(groups)-len(rows),"rows":rows,"limitations":["Undocumented public frontend endpoints; schema and access must be checked before scale.","RAS legal entity forms only, not group IFRS. No metrics promoted; report dates and units need validation.","No inference from missing records. Raw JSON numbers preserve source units; do not use for valuations or scale to RUB until unit and scope verified."] }
    Path("fns_disclosure_probe.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print("FNS_PROGRESS",len(groups),previous_count,len(rows)-previous_count,len(rows),len(groups)-len(rows),flush=True)
    print("FNS_RAW_METRICS",sum(bool(p["financial_fields"]["raw_values"]) for r in rows for p in r["reports"]),sum(len(p["financial_fields"]["raw_values"]) for r in rows for p in r["reports"]),flush=True)
    print("FNS_COVERAGE",len(rows),sum(bool(r["reports"]) for r in rows),sum(len(r["reports"]) for r in rows),json.dumps(dict(Counter(r["status"] for r in rows))),flush=True)
if __name__=="__main__": main()
