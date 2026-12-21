"""Merge source coverage without promoting provider claims to verified fundamentals."""
import json
from collections import Counter
from datetime import date,datetime,timezone
from hashlib import sha256
from pathlib import Path

FILES={"identity":"issuer_identity_candidates.json","ras":"mass_fundamental_profiles.json","ifrs":"ifrs_source_queue.json","finam":"finam_report_source_probe.json","baseline":"portfolio_engine/data/research_baseline_2026_12_19.json"}
def load():
    docs={}; hashes={}
    for k,path in FILES.items():
        raw=Path(path).read_bytes(); d=json.loads(raw)
        if d.get("research_only") is not True or d.get("trading_enabled") is not False: raise ValueError("Nonresearch input")
        docs[k]=d; hashes[k]=sha256(raw).hexdigest()
    for k in ("ras","ifrs","finam"):
        if docs[k]["identity_sha256"]!=hashes["identity"]: raise ValueError("Identity hash mismatch "+k)
    if docs["ifrs"]["profiles_sha256"]!=hashes["ras"]: raise ValueError("Profile hash mismatch")
    return docs,hashes

def index(rows,key):
    result={r[key]:r for r in rows}
    if len(result)!=len(rows): raise ValueError("Duplicate key "+key)
    return result

def valid_date(x,asof):
    try:
        if not isinstance(x,str) or len(x)!=10: return None
        d=date.fromisoformat(x)
        return d if d<=asof else None
    except ValueError: return None

def main():
    d,h=load()
    now=datetime.now(timezone.utc); today=now.date()
    groups=index(d["identity"]["issuer_groups"],"issuer_key")
    ras=index(d["ras"]["profiles"],"issuer_key")
    ifrs=index(d["ifrs"]["rows"],"issuer_key")
    finam=index(d["finam"]["rows"],"ticker")
    baseline=index(d["baseline"]["profiles"],"ticker")
    if set(groups)!=set(ras) or set(groups)!=set(ifrs): raise ValueError("Incomplete coverage")
    lookup={t:k for k,g in groups.items() for t in g["tickers"]}
    if any(t not in lookup for t in set(finam)|set(baseline)): raise ValueError("Unmapped source ticker")
    rows=[]
    for k,g in groups.items():
        r=ras[k]; q=ifrs[k]; tickers=g["tickers"]
        if r["tickers"]!=tickers or q["tickers"]!=tickers: raise ValueError("Ticker mismatch")
        b=[baseline[t] for t in tickers if t in baseline]
        f=[finam[t] for t in tickers if t in finam]
        if len(b)>1 or len(f)>1: raise ValueError("Ambiguous issuer source")
        b=b[0] if b else {}; f=f[0] if f else {}
        bd=valid_date(b.get("report_period_end"),today); fd=valid_date(f.get("report_date"),today)
        age=(today-fd).days if fd else None
        freshness="not_observed" if not f else "invalid_or_missing_period" if fd is None else "older_than_12_months" if age>365 else "current_year_or_recent_annual"
        if bd and fd and fd<bd: freshness="older_than_existing_baseline"
        if bd: route="existing_primary_research_update"
        elif f and freshness=="current_year_or_recent_annual": route="verify_finam_report_lead"
        elif q["status"]!="source_discovery_required": route="verify_saved_or_index_source"
        elif r["model_status"]=="preliminary_legal_entity_ratios_unit_consistency_unverified": route="ras_preliminary_find_group_ifrs"
        else: route="discover_primary_source"
        rows.append({"issuer_key":k,"tickers":tickers,"route":route,
            "baseline_period_end":bd.isoformat() if bd else None,
            "finam_report_date":fd.isoformat() if fd else None,"finam_period_age_days":age,"finam_freshness":freshness,
            "finam_status":f.get("status","not_sampled"),"finam_verified_report":False,
            "ras_model_status":r["model_status"],"legal_entity_sector_hint":r["legal_entity_sector_hint"],
            "ifrs_queue_status":q["status"],"fair_value":None,"trading_enabled":False})
    out={"research_only":True,"trading_enabled":False,"observed_at":now.isoformat(),"source_sha256":h,"rows":rows,
        "unresolved_instruments":d["ras"]["unresolved_instruments"],
        "limitations":["Routing only, no source upgraded or metrics merged across reporting bases.",
            "Provider report dates are claims, not verified periods. Overview refresh time is not report freshness.",
            "Existing baseline is dated research with its own limitations, not proof of current data or fair value."]}
    Path("unified_fundamental_coverage.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("UNIFIED_COVERAGE",len(rows),json.dumps(dict(Counter(r["route"] for r in rows))),flush=True)
    print("FINAM_FRESHNESS",json.dumps(dict(Counter(r["finam_freshness"] for r in rows if r["finam_status"]!="not_sampled"))),flush=True)
    print("BASELINE_FINAM_REGRESSION",json.dumps([r["tickers"] for r in rows if r["finam_freshness"]=="older_than_existing_baseline"]),flush=True)
if __name__=="__main__": main()
