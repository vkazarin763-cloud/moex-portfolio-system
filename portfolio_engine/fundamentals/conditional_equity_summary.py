"""Consolidate dated scenario valuations without ranking or investment decisions."""
import json
from pathlib import Path
from hashlib import sha256
from datetime import datetime,timezone

SPECS={
 "SBER":("sber_conditional_equity_research.json","conditional_normalized_value_rub_per_share","Bank dividend model; regulatory capital and exact ROE denominator unresolved."),
 "NVTK":("nvtk_conditional_equity_research.json","conditional_value_per_issued_share_rub","Cash conversion, JV distributions and borrowing unresolved."),
 "PLZL":("plzl_delayed_distribution_research.json","conditional_value_per_issued_share_rub","Finite payout horizon, no mine NAV or terminal assets; development financing unresolved."),
 "PHOR":("phor_conditional_equity_research.json","conditional_value_per_issued_share_rub","FY2025 cash anchor; latest interim tables and financing unresolved."),
 "X5":("x5_conditional_equity_research.json","conditional_value_per_issued_share_rub","Pre-IFRS16 model; FY2025 saved bridge and non-capex financing needs unresolved.")
}
def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only reports required")
    return d

def main():
    refresh=load("issuer_information_refresh.json")
    h=sha256(Path("issuer_information_refresh.json").read_bytes()).hexdigest()
    rows=[]
    for ticker,(path,field,scope) in SPECS.items():
        d=load(path)
        if d["ticker"]!=ticker or d["source_sha256"]!=h or d["observed_at"]!=refresh["observed_at"]:
            raise ValueError("Snapshot mismatch: "+ticker)
        if d.get("fair_value",d.get("current_fair_value")) is not None:
            raise ValueError("Unexpected fair value claim")
        scenarios=[{"scenario":s["scenario"]["id"],"conditional_rub_per_share":s[field]} for s in d["scenarios"]]
        if len(scenarios)!=3 or len({s["scenario"] for s in scenarios})!=3:
            raise ValueError("Scenario coverage mismatch")
        rows.append({"ticker":ticker,"report":path,"report_sha256":sha256(Path(path).read_bytes()).hexdigest(),
                     "model_status":d["status"],"scenarios":scenarios,"scope_limit":scope,
                     "primary_source_status":"current_turn_pdf_text_retrieved_visual_review_pending_and_saved_fy_bridge" if ticker=="X5" else "saved_evidence_requires_independent_source_reverification",
                     "fair_value":None,"investment_signal":None})
    out={"research_only":True,"trading_enabled":False,"observed_at":refresh["observed_at"],"analysis_created_at":datetime.now(timezone.utc).isoformat(),"source_sha256":h,"profiles":rows,
         "remaining_models":["GMKN","MTSS","YDEX"],"limitations":["Arithmetic success is not independent primary source verification. Previous source-status labels are not sufficient evidence.",
          "Scenario values use different horizons, cash definitions and assumptions; no ranking, upside or allocation.",
          "No verified current fair value or investment signals."]}
    Path("conditional_equity_summary.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Conditional equity research summary","Reference snapshot: "+out["observed_at"],"| Issuer | Stress | Reference | Recovery |","|---|---:|---:|---:|"]
    for row in rows:
        lines.append("| "+row["ticker"]+" | "+" | ".join(str(s["conditional_rub_per_share"]) if s["conditional_rub_per_share"] is not None else "withheld" for s in row["scenarios"])+" |")
    lines+=["","## Evidence and scope"]+["- "+p["ticker"]+": "+p["primary_source_status"]+"; "+p["scope_limit"] for p in rows]
    lines+=["","## Limitations"]+["- "+x for x in out["limitations"]]
    Path("conditional_equity_summary.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("CONDITIONAL_EQUITY_SUMMARY",json.dumps([{"ticker":p["ticker"],"scenarios":p["scenarios"],"primary_source_status":p["primary_source_status"]} for p in rows]))
    print("CONDITIONAL_EQUITY_COVERAGE",len(rows),sum(len(p["scenarios"]) for p in rows),0)
if __name__=="__main__":
    main()
