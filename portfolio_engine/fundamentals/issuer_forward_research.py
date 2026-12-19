"""Separate annual management outlooks from observed interim metrics; no investment actions."""
import json
from pathlib import Path
from datetime import date,datetime
from decimal import Decimal as D
from hashlib import sha256

UNIVERSE={"MTSS","NVTK","PHOR","PLZL","YDEX","SBER","X5","GMKN"}
def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only input")
    return d

def build(rules,dossiers,ledger):
    if rules["source_sha256"]!=dossiers["source_sha256"] or rules["observed_at"]!=dossiers["observed_at"]:
        raise ValueError("Snapshot mismatch")
    as_of=datetime.fromisoformat(rules["observed_at"]).date()
    if date.fromisoformat(ledger["retrieved_date"])>as_of: raise ValueError("Look-ahead guidance")
    profiles={p["ticker"]:p for p in dossiers["dossiers"]}
    if len(profiles)!=len(dossiers["dossiers"]) or set(profiles)!=UNIVERSE:
        raise ValueError("Issuer coverage mismatch")
    rows=[]
    for t,p in sorted(profiles.items()):
        guidance=[]; comparisons=[]
        for rec in ledger["records"]:
            if rec["ticker"]!=t: continue
            if date.fromisoformat(rec["publication_date"])>as_of: continue
            if not rec["source_url"].startswith("https://"): raise ValueError("Invalid source URL")
            for g in rec["guidance"]:
                row={**g,"period_start":rec["period_start"],"period_end":rec["period_end"],
                    "published_date":rec["publication_date"],"source_url":rec["source_url"],
                    "source_status":rec["source_status"],"actual_result":False}
                guidance.append(row)
                hits=[e for e in rules["evidence"].values() if e["ticker"]==t and e["type"]=="financial"
                      and e["data"].get("metric")==g["metric"] and e["data"].get("unit")==g["unit"]
                      and e["data"].get("period_end")==p["financial_period_end"]]
                if len(hits)!=1: continue
                e=hits[0]; v=D(str(e["data"]["value"]))
                if not v.is_finite(): continue
                quality=e.get("source_quality_override",e["status"])
                if "discrepancy" in quality: continue
                comparison={"metric":g["metric"],"observed_value":str(v),"observed_period_end":p["financial_period_end"],
                            "observed_evidence_id":e["id"],"observed_quality":quality,"guidance":row}
                # Annual guidance minus nine-month YTD is a conditional remaining-period requirement,
                # not an independent Q4 estimate. Do not extrapolate to the following calendar year.
                if (t=="YDEX" and g["metric"]=="adjusted_ebitda" and g["kind"]=="approximate"
                    and rec["period_start"]=="2026-01-01" and rec["period_end"]=="2026-12-31"
                    and p["financial_period_end"]=="2026-09-30"):
                    comparison.update(kind="implied_q4_to_reach_management_guidance",
                        conditional_q4_value=str(D(str(g["value"]))-v),
                        limitation="Rounded approximate full-year guidance minus rounded nine-month result; not actual Q4 or a forecast.")
                elif t=="SBER" and g["unit"]=="percent" and rec["period_end"]=="2027-12-31":
                    comparison["kind"]="guidance_vs_interim_reference_not_like_for_like_period"
                    if "value" in g:
                        comparison["change_pp"]=str(D(str(g["value"]))-v)
                    else:
                        comparison["change_pp_range"]=[str(D(str(g["low"]))-v),str(D(str(g["high"]))-v)]
                else: continue
                comparisons.append(comparison)
        forward=[g for g in guidance if g["period_start"]=="2027-01-01"]
        rows.append({"ticker":t,"status":"management_outlook_available" if forward else "forward_inputs_missing",
                     "management_guidance":guidance,"conditional_comparisons":comparisons,
                     "forecast_2027":None,"missing_requirements":["Comparable full-year base and explicit drivers for 2027",
                     "Quantified revenue/volume, margin, funding, taxes and cash flow assumptions appropriate to business"],
                     "limitations":["Calendar 2027 is a distinct 12-month horizon, not the next 12 months from the observation date.",
                         "Management outlooks remain conditional and can change. No share price forecast or recommendations."]})
    return {"research_only":True,"trading_enabled":False,"observed_at":rules["observed_at"],
            "source_sha256":rules["source_sha256"],"forecast_horizon":{"start":"2027-01-01","end":"2027-12-31"},
            "rows":rows,"limitations":ledger["limitations"]+["No numerical forecast is issued until defensible forward assumptions are available.",
             "No historical testing, fitted parameters, rankings, allocations or orders."]}
def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    rules=load("issuer_rule_research.json"); dossiers=load("issuer_research_dossiers.json")
    if sha256(raw).hexdigest()!=rules["source_sha256"]: raise ValueError("Refresh identity mismatch")
    ledger=load(Path(__file__).with_name("issuer_management_guidance_2026_12_19.json"))
    out=build(rules,dossiers,ledger)
    Path("issuer_forward_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Forward research inputs: calendar 2027","| Issuer | Management outlook records | 2027 outlook |","|---|---:|---|"]
    for row in out["rows"]:
        print("FORWARD_ROW",json.dumps({"ticker":row["ticker"],"status":row["status"],"comparisons":row["conditional_comparisons"]},ensure_ascii=False))
        lines.append("| "+row["ticker"]+" | "+str(len(row["management_guidance"]))+" | "+row["status"]+" |")
    lines+=["","## Limitations"]+["- "+s for s in out["limitations"]]
    Path("issuer_forward_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("FORWARD_COVERAGE",len(out["rows"]),sum(r["status"]=="management_outlook_available" for r in out["rows"]),
          sum(len(r["conditional_comparisons"]) for r in out["rows"]),sum(r["forecast_2027"] is not None for r in out["rows"]))
if __name__=="__main__":
    main()
