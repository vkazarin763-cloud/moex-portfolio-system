"""Reverse steady-state equity cash-flow requirements, not a fair-value estimate."""
import json
from datetime import date, datetime, timezone
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path

def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only input")
    return d

def n(v):
    x=D(str(v))
    if not x.is_finite(): raise ValueError("Nonfinite input")
    return x

def fmt(v):
    return str(v.quantize(D(".01")))

def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    h=sha256(raw).hexdigest()
    refresh=load("issuer_information_refresh.json")
    cap=load("ydex_capital_research.json")
    op=load("ydex_forward_operating_research.json")
    cash=load("ydex_cashflow_research.json")
    for d in (cap,op,cash):
        if d["source_sha256"]!=h or d["observed_at"]!=refresh["observed_at"] or d["ticker"]!="YDEX":
            raise ValueError("Snapshot mismatch")
    if op["capital_report_sha256"]!=sha256(Path("ydex_capital_research.json").read_bytes()).hexdigest():
        raise ValueError("Capital report mismatch")
    path=Path(__file__).with_name("ydex_valuation_reference_2026_12_20.json")
    ledger=load(path)
    now=datetime.now(timezone.utc)
    if date.fromisoformat(ledger["retrieved_date"])>now.date(): raise ValueError("Future source")
    seg=ledger["segment"]; rates=ledger["rates"]; a=ledger["assumptions"]
    asof=datetime.fromisoformat(refresh["observed_at"]).date()
    age=(asof-date.fromisoformat(rates["effective_date"])).days
    if not 0<=age<=7 or rates["unit"]!="percent per annum" or rates["source_url"]!="https://www.cbr.ru/hd_base/zcyc_params/":
        raise ValueError("Rate scope mismatch")
    if (ledger["ticker"]!="YDEX" or seg["unit"]!="billion RUB" or seg["period_end"]!="2026-09-30"
        or seg["comparison_period_end"]!="2025-09-30" or seg["source_url"]!=op["source_evidence"]["source_url"]):
        raise ValueError("Segment scope mismatch")
    for k,j in (("revenue","group_revenue"),("prior_revenue","prior_group_revenue"),
                ("adjusted_ebitda","group_ebitda"),("prior_adjusted_ebitda","prior_group_ebitda")):
        if n(seg["group"][k])!=n(op["source_evidence"]["consolidation"][j]):
            raise ValueError("Group data mismatch")
    ps=[r for r in op["source_evidence"]["segments"] if r["name"]=="personal_services"]
    if len(ps)!=1 or any(n(ps[0][k])!=n(seg["personal_services"][k]) for k in ("revenue","prior_revenue","adjusted_ebitda","prior_adjusted_ebitda")):
        raise ValueError("Personal services data mismatch")
    fin=seg["financial_services"]; group=seg["group"]
    carveout={}
    for period,prefix in (("current",""),("prior","prior_")):
        rev=n(fin[prefix+"revenue"]); e=n(fin[prefix+"adjusted_ebitda"])
        if rev<=0: raise ValueError("Invalid finance revenue")
        carveout[period]={"financial_services_revenue":str(rev),"financial_services_adjusted_ebitda":str(e),
            "financial_services_adjusted_ebitda_margin_pct":fmt(e/rev*100),
            "group_ebitda_less_financial_services_ebitda_arithmetic":str(n(group[prefix+"adjusted_ebitda"])-e)}
    values={r["basis"]:n(r["reference_share_value_billion_rub"]) for r in cap["capital_reference_rows"]}
    if set(values)!={"issuer_voting_ordinary_dated","moex_issued_class","issuer_all_ordinary_dated"}:
        raise ValueError("Capital scope mismatch")
    # Use both issued-share bases, not voting-only count as a valuation denominator.
    # Reverse identity: C1 = E * (r - g). No estimate of E or C1 is asserted.
    benchmark=n(rates["zero_coupon_yields"][str(a["benchmark_maturity_years"])])
    rows=[]
    for basis in ("moex_issued_class","issuer_all_ordinary_dated"):
        equity=values[basis]
        if equity<=0: raise ValueError("Invalid reference value")
        for premium in a["equity_risk_premium_pp"]:
            for growth in a["perpetual_nominal_growth_pct"]:
                r=benchmark+n(premium); g=n(growth)
                if not 0<=g<r<100: raise ValueError("Invalid steady-state assumptions")
                required=equity*(r-g)/100
                rows.append({"basis":basis,"reference_equity_value_billion_rub":str(equity),
                    "illustrative_equity_discount_rate_pct":str(r),"assumed_perpetual_nominal_growth_pct":str(g),
                    "required_next_year_sustainable_equity_cashflow_billion_rub":fmt(required)})
    out={"research_only":True,"trading_enabled":False,"ticker":"YDEX","observed_at":refresh["observed_at"],
         "analysis_created_at":now.isoformat(),"source_sha256":h,"ledger_sha256":sha256(path.read_bytes()).hexdigest(),
         "input_report_sha256":{p:sha256(Path(p).read_bytes()).hexdigest() for p in ("ydex_capital_research.json","ydex_forward_operating_research.json","ydex_cashflow_research.json")},
         "source_evidence":ledger,"financial_services_arithmetic":carveout,"reference_rows":rows,
         "status":"reverse_steady_state_requirements_not_fair_value",
         "missing_for_separate_valuation":{"financial_services":["standalone earnings and equity","regulatory capital and required reinvestment","cash available for upstream distributions"],
            "nonfinancial_business":["standalone operating cashflow and capex","tax, working capital and debt scope","intercompany eliminations and corporate cost allocation"],
            "group":["verified economic share count and minority interests","consistent discount rate and multi-year forecast"]},
         "fair_value":None,"verified_enterprise_value":None,
         "limitations":ledger["limitations"]+["Do not compare required equity cash flow directly with EBITDA or the mechanical OCF residual. No automated investment actions."]}
    Path("ydex_reverse_valuation_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Yandex reverse steady-state cash requirements","Rate reference: "+rates["effective_date"],"All cash requirements in RUB billion per year.",
           "| Share basis | Illustrative discount rate | Perpetual growth | Required next-year equity cash flow |","|---|---:|---:|---:|"]
    for row in rows:
        lines.append("| "+" | ".join(row[k] for k in ("basis","illustrative_equity_discount_rate_pct","assumed_perpetual_nominal_growth_pct","required_next_year_sustainable_equity_cashflow_billion_rub"))+" |")
    lines+=["","## Missing inputs"]
    for k,v in out["missing_for_separate_valuation"].items(): lines.append("- "+k+": "+", ".join(v))
    lines+=["","## Limitations"]+["- "+v for v in out["limitations"]]
    Path("ydex_reverse_valuation_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("YDEX_FINANCIAL_SERVICES_ARITHMETIC",json.dumps(carveout))
    print("YDEX_REVERSE_REQUIREMENTS",json.dumps(rows))
    print("YDEX_REVERSE_COVERAGE",len(rows),len(values),out["fair_value"] is not None)
if __name__=="__main__":
    main()
