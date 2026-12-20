"""Bounded public disclosure PDF inventory. Candidate hashes, not verified periods."""
from hashlib import sha256
from pathlib import Path
from datetime import datetime,timezone
from urllib.parse import urlsplit
import json
import requests
from portfolio_engine.data.issuer_disclosure_inventory import SOURCES,scan,safe_url

def inspect(ticker,url):
    hosts=SOURCES[ticker][1]
    if not safe_url(url,hosts) or not urlsplit(url).path.lower().endswith(".pdf"):
        return {"status":"unsupported_document"}
    try:
        with requests.get(url,timeout=(8,15),stream=True,allow_redirects=False) as r:
            if r.status_code!=200: return {"status":"unavailable","http_status":r.status_code}
            h=sha256(); total=0; prefix=b""
            for chunk in r.iter_content(65536):
                total+=len(chunk)
                if total>25_000_000: return {"status":"size_limit"}
                if len(prefix)<5: prefix=(prefix+chunk)[:5]
                h.update(chunk)
            if prefix!=b"%PDF-": return {"status":"not_pdf"}
            return {"status":"pdf_candidate_hashed","sha256":h.hexdigest(),"bytes":total}
    except requests.RequestException as e:
        return {"status":"unavailable","error_type":type(e).__name__}

def main():
    baseline=json.loads(Path("portfolio_engine/data/research_baseline_2026_12_19.json").read_text())
    periods={p["ticker"]:p["report_period_end"] for p in baseline["profiles"]}
    rows=[]
    known={"6e1e78c616291d7090fae77c3ce176662d87cfa7674a96d7f58d81415c203a09"}
    checkpoint=json.loads(Path("portfolio_engine/data/primary_document_checkpoint_2026_12_20.json").read_text())
    previous={(r["ticker"],r["url"]):r["sha256"] for r in checkpoint["rows"] if r.get("sha256")}
    seen=set()
    for ticker in ("NVTK","PLZL","X5","MTSS","YDEX"):
        index=scan(ticker,SOURCES[ticker],periods[ticker])
        candidates=[c for c in index["candidates"] if c["kind"]=="document_link" and urlsplit(c["url"]).path.lower().endswith(".pdf") and not any(t in c["label"].lower() for t in ("транскрипт","презентация","краткий обзор")) and c["year_tokens"] and max(c["year_tokens"])>=periods[ticker][:4]]
        for c in candidates[:3]:
            d=inspect(ticker,c["url"]); digest=d.get("sha256")
            rows.append({"ticker":ticker,"url":c["url"],"label":c["label"],**d,
                "comparison_to_checkpoint":("unavailable" if not digest else "unchanged" if previous.get((ticker,c["url"]))==digest else "changed_bytes" if (ticker,c["url"]) in previous else "not_in_checkpoint"),
                "known_reviewed_bytes":digest in known,"duplicate_bytes_in_run":digest in seen,
                "verified_period_end":None,"verified_new_report":False})
            if digest: seen.add(digest)
    out={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),"rows":rows,"financial_inputs_changed":False}
    Path("primary_document_inventory.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("PRIMARY_DOCUMENT_INVENTORY",json.dumps(out,ensure_ascii=False),flush=True)
    if not seen: raise SystemExit("No PDF candidates retrieved")
if __name__=="__main__": main()
