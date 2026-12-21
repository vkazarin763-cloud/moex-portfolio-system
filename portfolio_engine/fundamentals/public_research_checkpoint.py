"""Produce a minimal public-only, durable research checkpoint from reviewed artifacts."""
import json,re
from datetime import datetime,timezone,date
from hashlib import sha256
from pathlib import Path

def read(path):
    raw=Path(path).read_bytes(); d=json.loads(raw)
    if d.get("research_only") is not True or d.get("trading_enabled") is not False: raise ValueError("Nonresearch input")
    return d,sha256(raw).hexdigest()

def build(packet,identity):
    if not identity["directory_complete"]: raise ValueError("Incomplete identity")
    rows=[]; instruments=[]
    groups={g["issuer_key"]:g["tickers"] for g in identity["issuer_groups"]}
    if len(groups)!=len(identity["issuer_groups"]) or groups!={r["issuer_key"]:r["tickers"] for r in packet["rows"]}: raise ValueError("Issuer mismatch")
    actions={"refresh_primary_group_evidence_and_resolve_model_scope","obtain_and_review_primary_group_report","find_group_report_keep_ras_separate","discover_group_source"}
    for r in packet["rows"]:
        key=r["issuer_key"]; tickers=r["tickers"]; period=r["period_end"]
        if not re.fullmatch(r"INN:\d{10}|INN:\d{12}",key) or not tickers or any(not re.fullmatch(r"[A-Z0-9]{1,16}",t) for t in tickers): raise ValueError("Invalid issuer key/ticker")
        if period is not None and date.fromisoformat(period)>datetime.now(timezone.utc).date(): raise ValueError("Future period")
        if r["next_research_action"] not in actions: raise ValueError("Unexpected action")
        rows.append({"issuer_key":key,"tickers":tickers,"period_end":period,"next_research_action":r["next_research_action"],
            "cash_research":{} if r["cash_research"] is not None else None,
            "conditional_equity_research":{} if r["conditional_equity_research"] is not None else None})
    for x in identity["instruments"]:
        if not isinstance(x["secid"],str) or not re.fullmatch(r"[A-Za-zА-Яа-яЁё0-9_.-]{1,32}",x["secid"]) or not isinstance(x["boardid"],str) or not re.fullmatch(r"[A-Z0-9]{1,12}",x["boardid"]) or x["listlevel"] not in (1,2,3): raise ValueError("Instrument shape: "+repr({k:x[k] for k in ("secid","boardid","listlevel")}))
        if x["isin"] is not None and not re.fullmatch(r"[A-Z0-9]{12}",x["isin"]): raise ValueError("ISIN format")
        instruments.append({k:x[k] for k in ("secid","isin","boardid","listlevel")})
    if len({x["secid"] for x in instruments})!=len(instruments): raise ValueError("Duplicate security")
    counts={k:packet["counts"][k] for k in ("issuers","mapped_instruments","cash_models","cash_stress_models","conditional_equity_models","ras_cash_candidates","verified_fair_values","investment_signals")}
    if any(type(x) is not int or x<0 for x in counts.values()) or counts["verified_fair_values"] or counts["investment_signals"]: raise ValueError("Invalid counts")
    if counts["issuers"]!=len(rows) or counts["mapped_instruments"]!=sum(len(x["tickers"]) for x in rows): raise ValueError("Count mismatch")
    if counts["cash_models"]!=sum(x["cash_research"] is not None for x in rows) or counts["conditional_equity_models"]!=sum(x["conditional_equity_research"] is not None for x in rows): raise ValueError("Model count mismatch")
    return {"research_only":True,"trading_enabled":False,"schema_version":1,
       "packet":{"research_only":True,"trading_enabled":False,"observed_at":packet["observed_at"],"rows":rows,"counts":counts},
       "identity":{"research_only":True,"trading_enabled":False,"observed_at":identity["observed_at"],"directory_complete":True,
       "issuer_groups":[{"issuer_key":k,"tickers":v} for k,v in sorted(groups.items())],"instruments":instruments},
       "limitations":["Public exchange identifiers, dates and model availability only. Empty model objects are availability markers, not model payloads. No provider content, private account data or trade instructions."]}

def main():
    p,ph=read("market_research_packet.json"); i,ih=read("issuer_identity_candidates.json")
    out=build(p,i); out["source_sha256"]={"market_packet":ph,"identity":ih}
    raw=json.dumps(out,ensure_ascii=True,separators=(",",":"),sort_keys=True)
    Path("public_research_checkpoint.json").write_text(raw+"\n")
    # Chunk for safe transfer to version control by the maintainer; no access credentials.
    for n,start in enumerate(range(0,len(raw),3000)):
        print("PUBLIC_CHECKPOINT_CHUNK",n,raw[start:start+3000],flush=True)
    print("PUBLIC_CHECKPOINT_SHA",sha256(raw.encode()).hexdigest(),len(raw),flush=True)
if __name__=="__main__": main()
