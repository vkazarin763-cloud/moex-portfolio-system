"""Static business sensitivities from a single dated research snapshot, not forecasts."""
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
import json

UNIVERSE={"MTSS","NVTK","PHOR","PLZL","YDEX","SBER","X5","GMKN"}

def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only input")
    return d

def build(rules,dossiers):
    if rules["source_sha256"]!=dossiers["source_sha256"] or rules["observed_at"]!=dossiers["observed_at"]:
        raise ValueError("Source snapshot mismatch")
    profiles={p["ticker"]:p for p in dossiers["dossiers"]}
    if len(profiles)!=len(dossiers["dossiers"]) or set(profiles)!=UNIVERSE:
        raise ValueError("Universe mismatch")
    rows=[]
    for t in sorted(UNIVERSE):
        refs=[]
        def metric(name,unit):
            hits=[e for e in rules["evidence"].values() if e["ticker"]==t and e["type"]=="financial" and e["data"].get("metric")==name]
            if len(hits)!=1: raise ValueError("Missing or duplicate "+name)
            e=hits[0]; d=e["data"]
            if d["unit"]!=unit or d["period_end"]!=profiles[t]["financial_period_end"]:
                raise ValueError("Metric scope mismatch")
            v=D(str(d["value"]))
            if not v.is_finite() or v<=0: raise ValueError("Positive finite source required")
            q=e.get("source_quality_override",e["status"])
            if "discrepancy" in q: raise ValueError("Source discrepancy")
            refs.append({"id":e["id"],"metric":name,"value":str(v),"unit":unit,"quality":q,
                "source_url":e.get("primary_source_comparison",{}).get("source_url",e["source_url"])})
            return v
        try:
            if t in {"MTSS","YDEX","GMKN"}:
                name={"MTSS":"oibda","YDEX":"adjusted_ebitda","GMKN":"ebitda"}[t]
                unit="billion USD" if t=="GMKN" else "billion RUB"
                revenue=metric("revenue",unit); base=metric(name,unit)
                pp=D(".02") if t=="GMKN" else D(".01")
                if not 0<base<revenue: raise ValueError("Operating margin outside scope")
                adverse=D(".95")*(base-revenue*pp)
                favorable=D("1.05")*(base+revenue*pp)
                assumptions={"revenue_change_pct":"-5/+5","margin_change_pp":str(pp*100),
                             "margin_direction":"lower/higher respectively"}
                caveat="No segment mix, price-volume or cost attribution; no profit forecast."
            elif t=="NVTK":
                name="operating_cash_flow_less_cash_capex"
                unit="billion RUB"
                ocf=metric("operating_cash_flow",unit); capex=metric("cash_capex",unit)
                base=ocf-capex; adverse=ocf*D(".90")-capex*D("1.10"); favorable=ocf*D("1.10")-capex*D(".90")
                assumptions={"operating_cash_flow_change_pct":"-10/+10","cash_capex_change_pct":"+10/-10"}
                caveat="Simple cash residual, not issuer FCF or distributable cash."
            elif t=="PHOR":
                name="gross_profit"; unit="billion RUB"
                revenue=metric("revenue",unit); base=metric(name,unit); costs=revenue-base
                if costs<=0: raise ValueError("Invalid implied cost")
                adverse=revenue*D(".95")-costs*D("1.05")
                favorable=revenue*D("1.05")-costs*D(".95")
                assumptions={"revenue_change_pct":"-5/+5","implied_cost_of_sales_change_pct":"+5/-5"}
                caveat="Original PDF columns pending visual review; no product mix attribution."
            elif t=="PLZL":
                name="total_cash_cost_per_ounce"; unit="USD/oz"; base=metric(name,unit)
                adverse=base*D("1.10"); favorable=base*D(".90")
                assumptions={"unit_cost_change_pct":"+10/-10"}
                caveat="Higher costs adverse; no realized price or earnings prediction."
            elif t=="SBER":
                name="net_interest_margin"; unit="percent"; base=metric(name,unit)
                adverse=base-D(".5"); favorable=base+D(".5")
                assumptions={"net_interest_margin_change_pp":"-0.5/+0.5"}
                caveat="No interest income or profit estimate: earning-asset base and repricing unknown. Primary source pending."
            else:
                name="net_income_ifrs16"; unit="million RUB"
                base=metric(name,unit); op=metric("operating_profit_ifrs16",unit); expense=metric("net_finance_expense_ifrs16",unit)
                residual=base-op+expense
                adverse=op*D(".95")-expense*D("1.10")+residual
                favorable=op*D("1.05")-expense*D(".90")+residual
                assumptions={"operating_profit_change_pct":"-5/+5","net_finance_expense_change_pct":"+10/-10","other_net_items_fixed":str(residual)}
                caveat="Static earnings bridge; no tax feedback or forecast. PDF visual review pending."
            pending=any(any(w in r["quality"].lower() for w in ("pending","preliminary","unverified")) for r in refs)
            rows.append({"ticker":t,"status":"illustrative_primary_review_pending" if pending else "illustrative_saved_evidence",
                         "period_end":profiles[t]["financial_period_end"],"metric":name,"unit":unit,
                         "base":str(base),"adverse":str(adverse),"favorable":str(favorable),
                         "assumptions":assumptions,"evidence":refs,"limitations":caveat})
        except (ValueError,KeyError,ArithmeticError,TypeError) as e:
            rows.append({"ticker":t,"status":"withheld","reason":str(e),"evidence":refs})
    return {"research_only":True,"trading_enabled":False,"observed_at":rules["observed_at"],
            "source_sha256":rules["source_sha256"],"rows":rows,
            "limitations":["Author-selected static shocks; not forecasts, fair values, price or return scenarios.",
              "The baseline is a saved reporting period, not the next twelve months.",
              "Different units, periods and accounting scopes: no ranking or aggregation.",
              "No probabilities, backtesting, trading actions or capital allocation."]}

def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    rules=load("issuer_rule_research.json"); dossiers=load("issuer_research_dossiers.json")
    if sha256(raw).hexdigest()!=rules["source_sha256"]: raise ValueError("Refresh identity mismatch")
    report=build(rules,dossiers)
    Path("issuer_scenario_research.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Static business sensitivities","| Issuer | Metric | Unit | Adverse | Base | Favorable | Status |","|---|---|---|---:|---:|---:|---|"]
    for row in report["rows"]:
        print("SCENARIO_ROW",json.dumps({k:v for k,v in row.items() if k!="evidence"},ensure_ascii=False))
        lines.append("| "+" | ".join(str(row.get(k,"—")) for k in ("ticker","metric","unit","adverse","base","favorable","status"))+" |")
    lines+=["","## Limitations"]+["- "+s for s in report["limitations"]]
    Path("issuer_scenario_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("SCENARIO_COVERAGE",len(report["rows"]),sum(r["status"]!="withheld" for r in report["rows"]),
          sum(r["status"]=="illustrative_primary_review_pending" for r in report["rows"]))
if __name__=="__main__":
    main()
