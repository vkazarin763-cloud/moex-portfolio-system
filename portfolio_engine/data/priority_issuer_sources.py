"""Bounded discovery of priority issuer public report links."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from portfolio_engine.data.issuer_disclosure_inventory import scan
# Candidate investor index routes, not verified report URLs.
SOURCES={
 "OZON":("https://ir.ozon.com/financials/",{"ir.ozon.com"}),
 "MOEX":("https://www.moex.com/s1346",{"www.moex.com","moex.com"}),
 "KMAZ":("https://kamaz.ru/investors-and-shareholders/",{"kamaz.ru","www.kamaz.ru"}),
 "RENI":("https://www.renins.ru/investors/",{"renins.ru","www.renins.ru"}),
 "ASTR":("https://astra.ru/investors/",{"astra.ru","www.astra.ru"}),
 "IVAT":("https://iva.ru/investors/",{"iva.ru","www.iva.ru"}),
 "ALRS":("https://www.alrosa.ru/investors/results-reports/finance/",{"alrosa.ru","www.alrosa.ru"}),
 "HYDR":("https://www.rushydro.ru/investors/",{"rushydro.ru","www.rushydro.ru"}),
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
