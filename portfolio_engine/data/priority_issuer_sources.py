"""Bounded discovery of priority issuer public report links."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from portfolio_engine.data.issuer_disclosure_inventory import scan
# Candidate investor index routes, not verified report URLs.
SOURCES={
 "CHMF":("https://severstal.com/rus/ir/results_reports/financial_results/",{"severstal.com","www.severstal.com"}),
 "NLMK":("https://nlmk.com/ru/ir/results/",{"nlmk.com","www.nlmk.com"}),
 "MAGN":("https://mmk.ru/ru/investor/results-and-reports/",{"mmk.ru","www.mmk.ru"}),
 "RUAL":("https://rusal.ru/investors/financial-stat/",{"rusal.ru","www.rusal.ru"}),
 "RTKM":("https://www.company.rt.ru/ir/results_and_presentations/financials/",{"company.rt.ru","www.company.rt.ru"}),
}
def main():
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows=list(pool.map(lambda t:scan(t,SOURCES[t],"2025-12-31"),SOURCES))
    out={"research_only":True,"trading_enabled":False,"financial_inputs_changed":False,"rows":rows}
    Path("priority_issuer_sources.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    for r in rows:
        print("PRIORITY_SOURCE",r["ticker"],r["status"],len(r["candidates"]),json.dumps(r["candidates"][:8],ensure_ascii=False),flush=True)
if __name__=="__main__": main()
