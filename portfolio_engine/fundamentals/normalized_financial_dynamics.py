"""Research diagnostics from normalized annual candidate observations."""
import json
from collections import defaultdict
from decimal import Decimal as D
from pathlib import Path
from portfolio_engine.fundamentals.integrated_issuer_research import load

def main():
    data,h=load("normalized_financial_candidates.json")
    groups=defaultdict(lambda:defaultdict(dict))
    for r in data["rows"]:
        if r["promotion_allowed"] is not False:raise ValueError("Unexpected promotion")
        if r["status"]!="normalized_candidate_unverified" or r["scope_status"]!="explicit_consolidated_ifrs_text" or r.get("accounting_basis")!="IFRS 16" or r["period_months"]!=12:continue
        y=r["period_end"][:4]
        if r["period_start"]!=y+"-01-01" or r["period_end"]!=y+"-12-31":continue
        if r["metric"] not in ("revenue","operating_profit"):continue
        k=tuple(r[x] for x in ("issuer_key","ticker","currency","accounting_basis","source_sha256","source_url"))
        v=D(r["value_in_currency_units"])
        if not v.is_finite():raise ValueError("Nonfinite")
        g=groups[k][int(y)]
        if r["metric"] in g and g[r["metric"]]!=v:raise ValueError("Conflicting values")
        g[r["metric"]]=v
    rows=[]
    for k,years in groups.items():
        annual=[]
        for y,g in sorted(years.items()):
            if set(g)!={"revenue","operating_profit"} or g["revenue"]<=0:continue
            p=years.get(y-1,{})
            def growth(m):
                return str((g[m]/p[m]-1)*100) if p.get(m,D(0))>0 else None
            annual.append({"year":y,"revenue":str(g["revenue"]),"operating_profit":str(g["operating_profit"]),
                "operating_margin_pct":str(g["operating_profit"]/g["revenue"]*100),
                "revenue_growth_pct":growth("revenue"),"operating_profit_growth_pct":growth("operating_profit")})
        if annual:
            rows.append({**dict(zip(("issuer_key","ticker","currency","accounting_basis","source_sha256","source_url"),k)),
                "annual":annual,"status":"conditional_candidate_dynamics","promotion_allowed":False,"fair_value":None})
    out={"research_only":True,"trading_enabled":False,"source_sha256":h,"rows":rows,"promotion_allowed":False}
    Path("normalized_financial_dynamics.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("NORMALIZED_DYNAMICS",json.dumps(rows,ensure_ascii=False),flush=True)
if __name__=="__main__":main()
