"""Research-only MTS dividend policy scenarios, not a buyback or FCFE valuation."""
import json
from datetime import datetime, date, timezone
from decimal import Decimal as D
from pathlib import Path
from hashlib import sha256
from portfolio_engine.fundamentals.issuer_valuation_research import issued_value
from portfolio_engine.fundamentals.distribution_model import distribution_pv

def load(path):
    x=json.loads(Path(path).read_text(encoding="utf-8"))
    if x.get("research_only") is not True or x.get("trading_enabled") is not False:
        raise ValueError("Research-only inputs required")
    return x

def n(v):
    x=D(str(v))
    if not x.is_finite(): raise ValueError("Nonfinite input")
    return x

def fmt(x): return str(x.quantize(D(".01")))

def main():
    refresh=load("issuer_information_refresh.json")
    valuation=load("issuer_valuation_research.json")
    h=sha256(Path("issuer_information_refresh.json").read_bytes()).hexdigest()
    observed=datetime.fromisoformat(refresh["observed_at"])
    if valuation["source_sha256"]!=h or valuation["observed_at"]!=refresh["observed_at"]:
        raise ValueError("Snapshot mismatch")
    path=Path(__file__).with_name("mtss_conditional_equity_evidence_2026_12_20.json")
    e=load(path)
    a,p,b,r=e["actual"],e["policy"],e["buyback"],e["rate"]
    if e["ticker"]!="MTSS" or a["period_end"]!="2026-09-30" or a["unit"]!="billion RUB" or p["years"]!=[2027,2028]:
        raise ValueError("Issuer or policy scope")
    if n(p["dividend_fraction"])+n(p["buyback_fraction"])!=1 or n(b["market_ceiling_bn"])+n(b["direct_ceiling_bn"])!=n(b["ceiling_bn"]):
        raise ValueError("Policy arithmetic")
    now=datetime.now(timezone.utc)
    if date.fromisoformat(e["review_date"])>now.date() or not 0<=(observed.date()-date.fromisoformat(r["effective_date"])).days<=7:
        raise ValueError("Evidence date mismatch")
    profiles=[x for x in refresh["profiles"] if x["ticker"]=="MTSS"]
    refs=[x for x in valuation["profiles"] if x["ticker"]=="MTSS"]
    if len(profiles)!=1 or len(refs)!=1: raise ValueError("Issuer missing")
    value,classes,status=issued_value(profiles[0],observed)
    if value is None or len(classes)!=1 or classes!=refs[0]["classes"] or value!=n(refs[0]["issued_value_rub"]):
        raise ValueError("Market reference mismatch")
    shares=n(classes[0]["issued_shares"])
    rows=[]
    for s in e["scenarios"]:
        d1=n(s["total_return_2027_bn"])*n(p["dividend_fraction"])
        d2=n(s["total_return_2028_bn"])*n(p["dividend_fraction"])
        rate=(n(r["yield_10y_pct"])+n(s["premium_pp"]))/100
        g=n(s["terminal_growth_pct"])/100
        if not (d1>0 and d2>0 and 0<=g<rate<1): raise ValueError("Scenario domain")
        finite,terminal=distribution_pv([d1,d2],rate,g)
        per=lambda x: fmt(x*D(10)**9/shares)
        rows.append({"scenario":s,"discount_rate_pct":fmt(rate*100),
                     "hypothetical_dividend_2027_rub_per_issued_share":per(d1),
                     "hypothetical_dividend_2028_rub_per_issued_share":per(d2),
                     "oibda_2027_needed_at_20pct_bn":fmt(n(s["total_return_2027_bn"])/n(p["oibda_fraction_ceiling"])),
                     "oibda_2028_needed_at_20pct_bn":fmt(n(s["total_return_2028_bn"])/n(p["oibda_fraction_ceiling"])),
                     "two_year_dividend_pv_rub_per_issued_share":per(finite),
                     "conditional_value_per_issued_share_rub":per(finite+terminal),
                     "terminal_share_pct":fmt(100*terminal/(finite+terminal))})
    out={"research_only":True,"trading_enabled":False,"ticker":"MTSS","observed_at":refresh["observed_at"],
         "analysis_created_at":now.isoformat(),"source_sha256":h,"ledger_sha256":sha256(path.read_bytes()).hexdigest(),
         "source_evidence":e,"market_reference":classes,"scenarios":rows,"fair_value":None,
         "status":"hypothetical_dividend_continuation_not_current_fair_value","limitations":e["limitations"]}
    Path("mtss_conditional_equity_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# MTS conditional dividend research","| Scenario | 2027 dividend RUB | 2028 dividend RUB | Two-year PV RUB | Conditional continuation PV RUB |","|---|---:|---:|---:|---:|"]
    for row in rows:
        lines.append("| "+" | ".join([row["scenario"]["id"],row["hypothetical_dividend_2027_rub_per_issued_share"],row["hypothetical_dividend_2028_rub_per_issued_share"],row["two_year_dividend_pv_rub_per_issued_share"],row["conditional_value_per_issued_share_rub"]])+" |")
        print("MTSS_CONDITIONAL_VALUE",json.dumps(row))
    lines+=["","## Limitations"]+["- "+v for v in e["limitations"]]
    Path("mtss_conditional_equity_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("MTSS_CONDITIONAL_COVERAGE",len(rows),False)

if __name__=="__main__":
    main()
