"""Route all issuer groups into reusable research templates without promoting legal entity hints."""
import json
from collections import Counter
from pathlib import Path
from hashlib import sha256
from portfolio_engine.fundamentals.sector_model_engine import PILOT,TEMPLATES

HINTS={"oil_gas_extraction":"oil_gas","metals":"metals","chemicals":"chemicals","telecom":"telecom","retail":"retail","technology":"technology","information_services":"technology"}
BUSINESS_CANDIDATES={"CHMF":"metals","NLMK":"metals","MAGN":"metals","RUAL":"metals","RTKM":"telecom","ASTR":"technology","IVAT":"technology"}
PRIORITY={"existing_primary_research_update":0,"verify_finam_report_lead":1,"verify_saved_or_index_source":1,"ras_preliminary_find_group_ifrs":2,"discover_primary_source":3}
def main():
    raw=Path("unified_fundamental_coverage.json").read_bytes()
    u=json.loads(raw)
    c=json.loads(Path("portfolio_engine/data/public_research_checkpoint_2026_12_20.json").read_text())
    for d in (u,c):
        if d.get("research_only") is not True or d.get("trading_enabled") is not False: raise ValueError("Research scope")
    groups={r["issuer_key"]:r["tickers"] for r in c["identity"]["issuer_groups"]}
    if len(u["rows"])!=len(groups) or {r["issuer_key"]:r["tickers"] for r in u["rows"]}!=groups: raise ValueError("Identity mismatch")
    rows=[]
    for r in u["rows"]:
        known=[t for t in r["tickers"] if t in PILOT]
        if len(known)>1: raise ValueError("Ambiguous pilot")
        hint=r["legal_entity_sector_hint"]
        candidates={BUSINESS_CANDIDATES[t] for t in r["tickers"] if t in BUSINESS_CANDIDATES}
        if len(candidates)>1: raise ValueError("Ambiguous business candidate")
        sector=PILOT[known[0]] if known else next(iter(candidates)) if candidates else HINTS.get(hint)
        spec=TEMPLATES.get(sector,{})
        rows.append({"issuer_key":r["issuer_key"],"tickers":r["tickers"],"route":r["route"],"priority":PRIORITY[r["route"]],
            "sector_candidate":sector,"sector_status":"dated_pilot_mapping" if known else "business_mapping_candidate_requires_group_source" if candidates else "legal_entity_hint_only" if sector else "group_classification_required",
            "required_fields":spec.get("inputs",[]),"valuation_requirements":spec.get("missing_for_valuation",[]),
            "finam_report_date_candidate":r["finam_report_date"],"ifrs_queue_status":r["ifrs_queue_status"],
            "financial_inputs_changed":False,"fair_value":None,"investment_signal":None})
    rows.sort(key=lambda r:(r["priority"],r["issuer_key"]))
    out={"research_only":True,"trading_enabled":False,"source_sha256":sha256(raw).hexdigest(),"rows":rows}
    Path("sector_source_queue.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("SECTOR_QUEUE",len(rows),json.dumps(dict(Counter(r["sector_status"] for r in rows))))
    print("SECTOR_PRIORITY",json.dumps([r for r in rows if r["priority"]==1],ensure_ascii=False))
if __name__=="__main__": main()
