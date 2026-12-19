import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from portfolio_engine.data.moex_iss import MoexISSClient, _rows

def main():
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry
    session=requests.Session()
    session.mount("https://iss.moex.com/",HTTPAdapter(max_retries=Retry(total=4,connect=4,read=2,backoff_factor=2,status_forcelist=(429,500,502,503,504),allowed_methods=frozenset({"GET"}))))
    client=MoexISSClient(timeout=45,session=session)
    seen={}
    start=0
    for page in range(100):
        payload=client._get("engines/stock/markets/shares/securities.json",{"iss.only":"securities","primary_board":1,"limit":100,"start":start})
        rows=_rows(payload,"securities")
        print("MOEX_PAGE",page,start,len(rows),flush=True)
        if not rows:
            break
        before=len(seen)
        for raw in rows:
            row={k.lower():v for k,v in raw.items()}
            key=(row.get("secid"),row.get("boardid"))
            if not all(key):
                raise ValueError("Missing security or board")
            if key in seen and seen[key]!=row:
                raise ValueError("Conflicting security rows")
            seen[key]=row
        if len(seen)==before:
            # Market endpoint may ignore start/limit and return the entire table.
            # Confirm against an independent request without pagination parameters.
            full=_rows(client._get("engines/stock/markets/shares/securities.json",{"iss.only":"securities","primary_board":1}),"securities")
            reference={}
            for raw in full:
                row={k.lower():v for k,v in raw.items()}
                key=(row.get("secid"),row.get("boardid"))
                if not all(key) or key in reference:
                    raise ValueError("Invalid unpaginated inventory")
                reference[key]=row
            if len(reference)<=100 or set(reference)!=set(seen):
                raise ValueError("Repeated page without matching full-table inventory")
            print("MOEX_UNPAGINATED_MATCH",len(reference))
            break
        start+=len(rows)
    else:
        raise ValueError("Pagination cap reached")
    candidates=[]
    for row in seen.values():
        if row.get("listlevel") not in (1,2,3):
            continue
        candidates.append({k:row.get(k) for k in ("secid","boardid","isin","shortname","listlevel","lotsize","sectype","currencyid")})
    candidates.sort(key=lambda x:(x["listlevel"],x["secid"],x["boardid"]))
    report={"observed_at":datetime.now(timezone.utc).isoformat(),"raw_rows":len(seen),"listing_candidates":len(candidates),"by_level":dict(Counter(x["listlevel"] for x in candidates)),"by_sectype":dict(Counter(str(x["sectype"]) for x in candidates)),"candidates":candidates}
    # ISS SECTYPE 1 and 2: ordinary and preferred shares.
    # Other instrument types are retained in the raw inventory for audit.
    shares=[x for x in candidates if str(x["sectype"]) in ("1","2")]
    report["share_count"]=len(shares)
    report["shares_by_level"]=dict(Counter(x["listlevel"] for x in shares))
    report["shares"]=shares
    assert shares
    assert len({x["secid"] for x in shares})==len(shares)
    assert candidates
    Path("moex_listing_inventory.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print("MOEX_LISTING_INVENTORY",json.dumps({k:v for k,v in report.items() if k not in ("candidates","shares")},ensure_ascii=False))
if __name__=="__main__":
    main()
