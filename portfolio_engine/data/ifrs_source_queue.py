"""Research-only consolidated reporting source queue, with existing IR adapters."""
import json
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
from portfolio_engine.data.issuer_disclosure_inventory import SOURCES,scan

# Independently observed public index locations; document identity/period still requires validation.
EXTRA={
 "ALRS":("https://e-disclosure.ru/portal/files.aspx?id=199&type=4",{"e-disclosure.ru","www.e-disclosure.ru"}),
 "HYDR":("https://e-disclosure.ru/portal/files.aspx?id=8580&type=4",{"e-disclosure.ru","www.e-disclosure.ru"}),
 "RUAL":("https://www.rusal.ru/investors/financial-stat/msfo/",{"rusal.ru","www.rusal.ru"}),
}
def main():
    identity=Path("issuer_identity_candidates.json").read_bytes()
    raw=Path("mass_fundamental_profiles.json").read_bytes()
    i,p=json.loads(identity),json.loads(raw)
    for d in (i,p):
        if d.get("research_only") is not True or d.get("trading_enabled") is not False: raise ValueError("Research only")
    if p["identity_sha256"]!=sha256(identity).hexdigest(): raise ValueError("Identity hash mismatch")
    profiles={x["issuer_key"]:x for x in p["profiles"]}
    groups=i["issuer_groups"]
    if set(profiles)!={g["issuer_key"] for g in groups}: raise ValueError("Coverage mismatch")
    catalog=json.loads(Path("portfolio_engine/fundamentals/issuer_source_catalog.json").read_text())
    known={x["ticker"]:x["sources"] for x in catalog["issuers"]}
    sources={**SOURCES,**EXTRA}
    rows=[]
    for group in groups:
        key=group["issuer_key"]
        if profiles[key]["tickers"]!=group["tickers"]: raise ValueError("Ticker mismatch")
        idx=[{"ticker":t,"url":sources[t][0]} for t in group["tickers"] if t in sources]
        refs=[{"ticker":t,"source":v} for t in group["tickers"] for v in known.get(t,[])]
        rows.append({"issuer_key":key,"tickers":group["tickers"],"ras_status":profiles[key]["source_status"],
            "index_candidates":idx,"saved_catalog_candidates":refs,"scans":[],
            "status":"source_candidate" if idx or refs else "source_discovery_required","group_ifrs_verified":False})
    jobs=[(row,x["ticker"]) for row in rows for x in row["index_candidates"]]
    with ThreadPoolExecutor(max_workers=3) as pool:
        pending=[(row,t,pool.submit(scan,t,sources[t],"2025-01-01")) for row,t in jobs]
        for row,t,f in pending:
            try: result=f.result()
            except Exception as e: result={"ticker":t,"status":"unavailable","error_type":type(e).__name__,"candidates":[]}
            row["scans"].append(result)
            if result.get("candidates"): row["status"]="fresh_index_links_found_not_verified"
            print("IFRS_INDEX",t,result["status"],len(result["candidates"]),flush=True)
    out={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),
        "identity_sha256":sha256(identity).hexdigest(),"profiles_sha256":sha256(raw).hexdigest(),"rows":rows,
        "limitations":["Source queue only; saved catalog is not fresh verification and links may be non-IFRS.",
            "No new financial metrics promoted, no PDF parsing or trade actions.",
            "Unmapped sources are explicitly queued for discovery. No inference of absent disclosure."]}
    Path("ifrs_source_queue.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print("IFRS_QUEUE_COVERAGE",len(rows),json.dumps(dict(Counter(r["status"] for r in rows))),len(jobs),sum(len(s.get("candidates",[])) for r in rows for s in r["scans"]),flush=True)
if __name__=="__main__": main()
