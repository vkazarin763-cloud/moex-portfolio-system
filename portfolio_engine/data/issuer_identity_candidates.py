"""Read-only issuer discovery: exact MOEX SECID + ISIN, never fuzzy names."""
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from portfolio_engine.data.moex_iss import MoexISSClient, _rows
from portfolio_engine.fundamentals.issuer_mapping import _valid_inn

DIRECTORY="https://iss.moex.com/iss/securities.json"
FIELDS=("secid","isin","emitent_id","emitent_inn","emitent_title","primary_boardid")

def discover(client, max_pages=60):
    rows=[]
    seen=set()
    start=0
    for _ in range(max_pages):
        payload=client._get("securities.json",{"iss.only":"securities","engine":"stock","market":"shares","is_trading":1,"start":start,"limit":100})
        page=[{str(k).lower():v for k,v in x.items()} for x in _rows(payload,"securities")]
        if not page:
            return rows,True,"end_of_directory"
        if not all("secid" in x and "isin" in x for x in page):
            raise ValueError("Directory lacks exact security identifiers")
        digest=sha256(json.dumps(page,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if digest in seen:
            return rows,False,"repeated_page"
        seen.add(digest)
        rows.extend({k:x.get(k) for k in FIELDS} for x in page)
        start+=len(page)
    return rows,False,"page_limit"

def reconcile(shares, directory):
    index=defaultdict(set)
    for row in directory:
        key=(row.get("secid"),row.get("isin"))
        index[key].add(tuple(row.get(k) for k in FIELDS))
    instruments=[]
    inn_to_ids=defaultdict(set)
    id_to_inns=defaultdict(set)
    for share in shares:
        key=(share["secid"],share.get("isin"))
        row={"secid":key[0],"isin":key[1],"boardid":share["boardid"],"listlevel":share["listlevel"],
             "status":"unresolved","issuer_key":None,"directory_record":None}
        candidates=index.get(key,set()) if key[1] else set()
        if len(candidates)!=1:
            row["reason"]="missing_exact_match" if not candidates else "ambiguous_exact_match"
        else:
            match=dict(zip(FIELDS,next(iter(candidates))))
            row["directory_record"]=match
            inn=str(match.get("emitent_inn") or "").strip()
            eid=str(match.get("emitent_id") or "").strip()
            if not _valid_inn(inn) or not eid.isdigit() or int(eid)<=0:
                row["reason"]="invalid_or_missing_inn_or_exchange_issuer_id"
            else:
                row.update(status="exchange_identity_candidate",issuer_key="INN:"+inn,reason=None)
                inn_to_ids[inn].add(eid)
                id_to_inns[eid].add(inn)
        instruments.append(row)
    groups=defaultdict(list)
    for row in instruments:
        if row["issuer_key"] is None: continue
        inn=row["issuer_key"].split(":",1)[1]
        eid=str(row["directory_record"]["emitent_id"])
        if len(inn_to_ids[inn])!=1 or len(id_to_inns[eid])!=1:
            row.update(status="unresolved",issuer_key=None,reason="conflicting_issuer_identifiers")
            continue
        groups[row["issuer_key"]].append(row["secid"])
    return instruments,[{"issuer_key":k,"tickers":sorted(v),"status":"exchange_identity_candidate_not_independently_verified"} for k,v in sorted(groups.items())]

def main():
    raw=Path("moex_listing_inventory.json").read_bytes()
    inv=json.loads(raw)
    shares=inv["shares"]
    if not shares or len(shares)!=len({s["secid"] for s in shares}) or len(shares)!=inv["share_count"]:
        raise ValueError("Invalid share inventory")
    client=MoexISSClient(timeout=20)
    directory,complete,reason=discover(client)
    instruments,groups=reconcile(shares,directory)
    if not complete:
        # A partial directory cannot rule out conflicting records on later pages.
        for row in instruments:
            if row["issuer_key"]:
                row.update(status="unresolved",issuer_key=None,reason="directory_incomplete")
        groups=[]
    out={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),
         "inventory_sha256":sha256(raw).hexdigest(),"inventory_observed_at":inv["observed_at"],
         "directory_url":DIRECTORY,"directory_complete":complete,"directory_stop_reason":reason,
         "directory_rows":len(directory),"directory_sha256":sha256(json.dumps(directory,sort_keys=True,ensure_ascii=False).encode()).hexdigest(),
         "instruments":instruments,"issuer_groups":groups,"independent_verification":False,
         "limitations":["Exact exchange identity candidates only; not FNS or issuer-disclosure verification.",
                        "No document discovery, issuer sector classification, financial values or orders.",
                        "Unresolved instruments remain in coverage; never infer legal identity by name or ticker suffix."]}
    Path("issuer_identity_candidates.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print("ISSUER_IDENTITY_COVERAGE",len(shares),len(groups),sum(len(g["tickers"]) for g in groups),json.dumps(dict(Counter(r["reason"] for r in instruments if r["reason"])),ensure_ascii=False),complete,reason,len(directory))
    print("ISSUER_MULTI_CLASS",json.dumps([g for g in groups if len(g["tickers"])>1],ensure_ascii=False))
    if not groups: raise SystemExit("No usable identity candidates")
if __name__=="__main__":
    main()
