"""Unified bounded official report discovery; no automatic financial promotion."""
import json
from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from portfolio_engine.data.issuer_disclosure_inventory import SOURCES as CORE,scan
from portfolio_engine.data.priority_issuer_sources import SOURCES as PRIORITY
from portfolio_engine.fundamentals.integrated_issuer_research import load,index

def main():
    d,h=load("integrated_issuer_research.json")
    rows=index(d["rows"])
    registry={**CORE,**PRIORITY}
    tasks=[]
    for k,r in rows.items():
        matches=[t for t in r["tickers"] if t in registry]
        if len(matches)>1: raise ValueError("Ambiguous source registry")
        if matches: tasks.append((k,matches[0],r["financial_period_end"] or "2025-12-31"))
    def discover(task):
        k,t,period=task
        return k,scan(t,registry[t],period)
    with ThreadPoolExecutor(max_workers=4) as pool:
        observed=dict(pool.map(discover,tasks))
    output=[]
    for k,r in rows.items():
        source=observed.get(k)
        docs=[x for x in source["candidates"] if x["kind"]=="document_link"] if source else []
        output.append({"issuer_key":k,"tickers":r["tickers"],"source":source,
            "document_candidates":docs,"status":("document_candidates_found" if docs else source["status"]) if source else "official_source_registration_required",
            "financial_inputs_promoted":False})
    counts=dict(Counter(r["status"] for r in output))
    out={"research_only":True,"trading_enabled":False,"source_sha256":h,"counts":counts,"rows":output}
    Path("unified_report_discovery.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print("UNIFIED_REPORT_DISCOVERY",json.dumps(counts),flush=True)
    for r in output:
        if r["source"]: print("REPORT_SOURCE",r["source"]["ticker"],r["status"],len(r["document_candidates"]),flush=True)
if __name__=="__main__": main()
