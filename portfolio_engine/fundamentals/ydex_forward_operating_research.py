"""Yandex segment earnings bridge and illustrative calendar 2027 operating scenarios."""
import json
from pathlib import Path
from decimal import Decimal as D
from datetime import datetime,date,timezone
from hashlib import sha256

def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only source required")
    return d

def num(x):
    v=D(str(x))
    if not v.is_finite(): raise ValueError("Nonfinite input")
    return v

def rounded(x):
    return str(x.quantize(D(".01")))

def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    refresh=load("issuer_information_refresh.json")
    capital=load("ydex_capital_research.json")
    h=sha256(raw).hexdigest()
    if capital["source_sha256"]!=h or capital["observed_at"]!=refresh["observed_at"] or capital["ticker"]!="YDEX":
        raise ValueError("Snapshot mismatch")
    path=Path(__file__).with_name("ydex_segment_evidence_2026_12_20.json")
    ledger=load(path)
    now=datetime.now(timezone.utc)
    if date.fromisoformat(ledger["retrieved_date"])>now.date(): raise ValueError("Future source")
    if (ledger["ticker"]!="YDEX" or ledger["unit"]!="billion RUB" or ledger["period_end"]!="2026-09-30"
        or ledger["comparison_period_end"]!="2025-09-30" or capital["ttm_period_end"]!=ledger["period_end"]):
        raise ValueError("Scope mismatch")
    c=ledger["consolidation"]
    i=capital["evidence"]["interim"]
    for k,j in (("group_ebitda","adjusted_ebitda"),("prior_group_ebitda","prior_adjusted_ebitda"),
                ("group_revenue","revenue"),("prior_group_revenue","prior_revenue")):
        if num(c[k])!=num(i[j]): raise ValueError("Group data mismatch")
    segments=ledger["segments"]
    if len(segments)!=6 or len({r["name"] for r in segments})!=6: raise ValueError("Segment coverage")
    current_total=sum(num(r["adjusted_ebitda"]) for r in segments)
    prior_total=sum(num(r["prior_adjusted_ebitda"]) for r in segments)
    residual=num(c["segment_ebitda_subtotal"])-current_total
    residual_prior=num(c["prior_segment_ebitda_subtotal"])-prior_total
    if max(abs(residual),abs(residual_prior))>D(".4"): raise ValueError("Segment rounding exceeds tolerance")
    if num(c["segment_ebitda_subtotal"])+num(c["intersegment_ebitda_effect"])!=num(c["group_ebitda"]):
        raise ValueError("Current group reconciliation")
    if num(c["prior_segment_ebitda_subtotal"])+num(c["prior_intersegment_ebitda_effect"])!=num(c["prior_group_ebitda"]):
        raise ValueError("Prior group reconciliation")
    contributions=[{"segment":r["name"],"change_adjusted_ebitda_billion_rub":str(num(r["adjusted_ebitda"])-num(r["prior_adjusted_ebitda"]))} for r in segments]
    contributions.extend([{"segment":"intersegment_effect","change_adjusted_ebitda_billion_rub":str(num(c["intersegment_ebitda_effect"])-num(c["prior_intersegment_ebitda_effect"]))},
                          {"segment":"rounding_residual","change_adjusted_ebitda_billion_rub":str(residual-residual_prior)}])
    delta=num(c["group_ebitda"])-num(c["prior_group_ebitda"])
    if sum(num(r["change_adjusted_ebitda_billion_rub"]) for r in contributions)!=delta: raise ValueError("Bridge mismatch")
    g=ledger["guidance_recheck"]
    if (g["capex_pct_revenue_range_next_few_years"]!=capital["management_guidance"]["capex_pct_revenue_range_next_few_years"]
        or num(g["fy2026_adjusted_ebitda_approx"])!=num(capital["management_guidance"]["fy2026_adjusted_ebitda_billion_rub_approx"])
        or g["revenue_forecast_reinstated"] is not False):
        raise ValueError("Guidance mismatch")
    rev=num(capital["ttm_billion_rub"]["revenue"])
    ebitda=num(capital["ttm_billion_rub"]["adjusted_ebitda"])
    if not 0<ebitda<rev: raise ValueError("Invalid reference margin")
    margin=ebitda/rev
    lo,hi=[num(v)/100 for v in g["capex_pct_revenue_range_next_few_years"]]
    if not 0<lo<=hi<1: raise ValueError("Invalid capex range")
    hurdle=num(g["fy2026_adjusted_ebitda_approx"])
    rows=[]
    # Assumptions are independent illustrative levels relative to dated TTM, not forecast FY2026.
    for name,growth,shift,capex_share in (
        ("lower_margin_flat_revenue",D("0"),D("-.02"),hi),
        ("unchanged_margin_higher_revenue",D(".10"),D("0"),(lo+hi)/2),
        ("higher_margin_higher_revenue",D(".20"),D(".02"),lo)):
        r=rev*(1+growth); m=margin+shift
        if not 0<m<1: raise ValueError("Invalid scenario margin")
        e=r*m; capex=r*capex_share
        rows.append({"label":name,"assumed_annual_revenue_change_vs_ttm_pct":str(growth*100),
            "assumed_margin_change_pp":str(shift*100),"assumed_capex_pct_revenue":str(capex_share*100),
            "conditional_revenue_billion_rub":rounded(r),"conditional_adjusted_ebitda_billion_rub":rounded(e),
            "conditional_capex_billion_rub":rounded(capex),
            "adjusted_ebitda_less_capex_arithmetic_billion_rub":rounded(e-capex),
            "difference_vs_fy2026_guidance_billion_rub":rounded(e-hurdle)})
    cash=ledger["cash"]
    out={"research_only":True,"trading_enabled":False,"ticker":"YDEX","observed_at":refresh["observed_at"],
         "analysis_created_at":now.isoformat(),"source_sha256":h,"capital_report_sha256":sha256(Path("ydex_capital_research.json").read_bytes()).hexdigest(),
         "ledger_sha256":sha256(path.read_bytes()).hexdigest(),"source_evidence":ledger,
         "status":"illustrative_calendar_2027_operating_scenarios_not_forecast","segment_bridge":{"group_change_billion_rub":str(delta),"contributions":contributions},
         "ttm_reference":{"revenue_billion_rub":str(rev),"adjusted_ebitda_billion_rub":str(ebitda),"adjusted_ebitda_margin_pct":rounded(margin*100)},
         "cash_reference":{"period_end":ledger["period_end"],"ocf_less_ppe_and_intangible_purchase_billion_rub":str(num(cash["ocf"])-num(cash["ppe_and_intangible_purchase"])),"prior_same_period_billion_rub":str(num(cash["prior_ocf"])-num(cash["prior_ppe_and_intangible_purchase"]))},
         "revenue_at_unchanged_ttm_margin_to_match_fy2026_ebitda_guidance_billion_rub":rounded(hurdle/margin),
         "scenarios":rows,"limitations":ledger["limitations"]+[
           "Scenario revenue levels 0/10/20% above dated TTM and margin shifts -2/0/+2pp are author-selected, not year-on-year FY2027 growth forecasts.",
           "CAPEX 12/11/10% is an illustrative use of the management range, not a calendar 2027 commitment.",
           "Adjusted EBITDA minus CAPEX is arithmetic only, not operating cash flow, FCF, FCFE, or distributable cash.",
           "No probability, fair value, price target, ranking, historical calibration or orders."]}
    Path("ydex_forward_operating_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Yandex conditional calendar 2027 operating scenarios","TTM reference: "+capital["ttm_period_end"],
           "| Scenario | Revenue | Adjusted EBITDA | CAPEX | EBITDA less CAPEX (not FCF) |","|---|---:|---:|---:|---:|"]
    for r in rows:
        lines.append("| "+" | ".join(r[k] for k in ("label","conditional_revenue_billion_rub","conditional_adjusted_ebitda_billion_rub","conditional_capex_billion_rub","adjusted_ebitda_less_capex_arithmetic_billion_rub"))+" |")
    lines+=["","## Limitations"]+["- "+s for s in out["limitations"]]
    Path("ydex_forward_operating_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("YDEX_SEGMENT_BRIDGE",json.dumps(out["segment_bridge"]))
    print("YDEX_FORWARD_SCENARIOS",json.dumps(rows))
    print("YDEX_FORWARD_COVERAGE",len(segments),len(rows))
if __name__=="__main__":
    main()
