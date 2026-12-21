"""Prospective follow-up queue for registered economic research questions."""
import json
from datetime import date, datetime, timezone
from pathlib import Path
from hashlib import sha256

def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only source required")
    return d

def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    refresh=load("issuer_information_refresh.json")
    rules=load("issuer_rule_research.json")
    universe=load("portfolio_universe_research.json")
    h=sha256(raw).hexdigest()
    for doc in (rules,universe):
        if doc["source_sha256"]!=h or doc["observed_at"]!=refresh["observed_at"]:
            raise ValueError("Snapshot mismatch")
    registry_path=Path(__file__).with_name("prospective_research_registry_2026_12_20.json")
    registry=load(registry_path)
    registered=date.fromisoformat(registry["registered_on"])
    now=datetime.now(timezone.utc)
    if registered>now.date(): raise ValueError("Registration date in future")
    profiles={p["ticker"]:p for p in universe["issuer_profiles"]}
    current={}
    for p in rules["reviews"]:
        for hypothesis in p["hypotheses"]:
            key=(p["ticker"],hypothesis["rule_id"])
            if key in current: raise ValueError("Duplicate rule")
            current[key]=hypothesis
    registered_keys={(r["ticker"],r["rule_id"]) for r in registry["entries"]}
    if len(registered_keys)!=len(registry["entries"]):
        raise ValueError("Duplicate registration")
    watch=refresh.get("reporting_watch") or {}
    candidates=watch.get("candidates",[])
    rows=[]
    for entry in registry["entries"]:
        t,rid=entry["ticker"],entry["rule_id"]
        p=profiles.get(t)
        hypothesis=current.get((t,rid))
        period=p["period_end"] if p else None
        ref=date.fromisoformat(entry["reference_period_end"])
        candidate_count=sum(c["ticker"]==t for c in candidates)
        if p is None or hypothesis is None:
            status="registered_rule_unavailable"
        elif date.fromisoformat(period)<ref:
            status="older_reporting_period_requires_review"
        elif date.fromisoformat(period)>ref:
            status="new_reporting_period_requires_comparability_review"
        elif candidate_count:
            status="possible_disclosure_requires_primary_review"
        else:
            status="awaiting_new_primary_disclosure"
        # A new period is only a prompt for an independent review. Neither a
        # repeated predicate nor its reversal establishes causality or a prediction outcome.
        rows.append({**entry,"status":status,"current_reporting_period_end":period,
                     "current_rule_status":hypothesis.get("status") if hypothesis else None,
                     "current_evidence_readiness":hypothesis.get("evidence_readiness") if hypothesis else None,
                     "reporting_candidate_count":candidate_count,
                     "review_outcome":None,"economic_effect_verified":False})
    extra=[{"ticker":t,"rule_id":rid} for t,rid in sorted(set(current)-registered_keys)]
    counts={}
    for row in rows:
        counts[row["status"]]=counts.get(row["status"],0)+1
    out={"research_only":True,"trading_enabled":False,"registered_on":registry["registered_on"],
         "reference_run":registry["reference_run"],"registry_sha256":sha256(registry_path.read_bytes()).hexdigest(),
         "reference_rules_blob_sha":registry["reference_rules_blob_sha"],"snapshot_observed_at":refresh["observed_at"],
         "review_generated_at":now.isoformat(),"source_sha256":h,"rows":rows,"counts":counts,
         "unregistered_current_rules":extra,"reporting_watch_complete_within_scope":watch.get("coverage_complete",False),
         "limitations":registry["limitations"]+["No verified outcome is produced automatically.",
            "A missing headline does not establish that no disclosure exists. Financial baseline updates remain a separate task.",
            "No historical performance measurement, prices, allocations or orders."]}
    Path("prospective_research_followup.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Prospective economic research follow-up",
           "Registration: "+out["registered_on"],"Snapshot: "+out["snapshot_observed_at"],
           "| Issuer | Question | Reference period | Current period | Review status |",
           "|---|---|---|---|---|"]
    for row in rows:
        lines.append("| "+" | ".join(str(row.get(k) or "N/A") for k in (
            "ticker","rule_id","reference_period_end","current_reporting_period_end","status"))+" |")
    for row in rows:
        lines.append("- "+row["ticker"]+" / "+row["rule_id"]+": "+row["review_question"])
    lines+=["","## Limitations"]+["- "+v for v in out["limitations"]]
    Path("prospective_research_followup.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("PROSPECTIVE_RESEARCH_COVERAGE",len(rows),json.dumps(counts),len(extra))
if __name__=="__main__":
    main()
