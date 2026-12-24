"""Read-only expanded futures research from the Dec 20 AI Screener shortlist.

Shortlist is a frozen research input, not a live screener integration.
Discovery uses the active Finam Trade API catalog. Every captured block is
independent; gaps/rotations never become hypothetical fills.
"""
import argparse
import asyncio
from collections import Counter
from datetime import datetime,timezone
from itertools import combinations
from math import lcm
import json
import os
from pathlib import Path
import time
from urllib.parse import quote

from arbitrage.carry_scan import catalog,NAME
from arbitrage.finam_probe import request,SYMBOL
from arbitrage.perp_dated import spec
from arbitrage.market_data import timestamp_ms
from arbitrage.live_basis import Pair
from arbitrage.stream_probe import observe
from arbitrage.intraday_research import experiment,HORIZONS

SHORTLIST=("SBER","GAZP","VTBR","LKOH","T","ROSN","SMLT","OZON","PLZL","NVTK",
           "YDEX","GMKN","VKCO","ALRS","AFLT","TATN","MOEX","PHOR","X5")
ALIASES={"SBER":("SBER","SBRF"),"GAZP":("GAZP","GAZR"),"PLZL":("PLZL","PLZLM")}
PERPETUALS={"SBER":"SBERF@RTSX","GAZP":"GAZPF@RTSX"}


def discover(assets,year,month):
    active={a["symbol"]:a for a in assets if a.get("type")=="FUTURES"
            and a.get("mic")=="RTSX" and isinstance(a.get("symbol"),str)
            and SYMBOL.fullmatch(a["symbol"]) and a["symbol"].endswith("@RTSX")}
    groups={}
    for base in SHORTLIST:
        names=ALIASES.get(base,(base,))
        dated=[]
        for s,a in active.items():
            m=NAME.fullmatch(str(a.get("name","")))
            if m and m[1] in names and (2000+int(m[3]),int(m[2]))>=(year,month):
                dated.append((2000+int(m[3]),int(m[2]),s))
        # Never choose between ambiguous contracts in the same expiry month.
        counts=Counter(x[:2] for x in dated)
        dates=[x for x in sorted(dated) if counts[x[:2]]==1][:4]
        perp=PERPETUALS.get(base)
        groups[base]=dict(perpetual=perp if perp in active else None,
                          dated=[x[2] for x in dates])
    return groups


def auth():
    token=request("/v1/sessions",secret=os.environ["FINAM_SECRET"])[0]["token"]
    details=request("/v1/sessions/details",token=token)[0]
    ids=details.get("account_ids",details.get("accountIds"))
    if not isinstance(ids,list) or len(ids)!=1 or not isinstance(ids[0],str) or not ids[0]:
        raise ValueError("single account required")
    return token,quote(ids[0],safe="")


def validated(group,fetch,now):
    metadata={}
    dated=[]
    perp=group["perpetual"]
    candidates=([perp] if perp else [])+group["dated"]
    rejected=[]
    for s in candidates:
        try:
            data=fetch(s)
            size,scale=spec(s,data,s==perp,now)
            if s!=perp:
                expiry=timestamp_ms(data["future_details"]["expiration_date"])
                dated.append((expiry,s))
            metadata[s]=(size,scale)
        except Exception as exc:
            rejected.append(dict(symbol=s,error=type(exc).__name__))
    counts=Counter(x[0] for x in dated)
    selected=([perp] if perp in metadata else [])+[s for expiry,s in sorted(dated) if counts[expiry]==1][:2]
    pairs=[]
    units={}
    for l,r in combinations(selected,2):
        name=l.split("@")[0]+"/"+r.split("@")[0]
        pairs.append(Pair(name,l,r,metadata[l][1],metadata[r][1]))
        units[name]=lcm(metadata[l][0],metadata[r][0])
    return selected,pairs,units,rejected


def capture(base,group,folder,seconds,token,account):
    def fetch(s):
        return request("/v1/assets/"+s+"?account_id="+account,token=token)[0]
    symbols,pairs,units,rejected=validated(group,fetch,time.time_ns()//1000000)
    manifest=dict(base=base,symbols=symbols,rejected=rejected,hedge_units=units,
                  duration_seconds=seconds,underlying_match="catalog_name_heuristic",
                  permission_verified=False)
    if not pairs:
        return dict(**manifest,status="no_compatible_pair",reports=[])
    folder.mkdir(parents=True,exist_ok=False)
    strict=folder/"strict.jsonl"
    confirmed=folder/"confirmed.jsonl"
    with strict.open("x",encoding="utf-8") as sf,confirmed.open("x",encoding="utf-8") as cf:
        rc=asyncio.run(observe(symbols,seconds,token,confirmed_file=cf,
                               pair_set=pairs,strict_file=sf))
    reports=[]
    for path,mode in ((strict,"strict_source_filter"),(confirmed,"consistent_only")):
        with path.open(encoding="utf-8") as f:
            rows=[json.loads(line) for line in f]
        for pair in pairs:
            subset=[r for r in rows if r["pair"]==pair.name]
            for horizon in HORIZONS:
                report=experiment(subset,units[pair.name],mode,horizon)
                report.update(pair=pair.name,hedge_units=units[pair.name],stream_status=rc)
                reports.append(report)
    return dict(**manifest,status="ok" if rc==0 else "stream_error",reports=reports)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seconds",type=int,default=60)
    p.add_argument("--rounds",type=int,default=1)
    p.add_argument("--output",default="expanded-research")
    a=p.parse_args()
    if not 1<=a.seconds<=300 or not 1<=a.rounds<=5:
        p.error("seconds 1..300, rounds 1..5")
    root=Path(a.output)
    root.mkdir(exist_ok=False)
    token,account=auth()
    now=datetime.now(timezone.utc)
    groups=discover(catalog(token),now.year,now.month)
    (root/"discovery.json").write_text(json.dumps(dict(shortlist=SHORTLIST,
        shortlist_date="2026-12-20",groups=groups),indent=2),encoding="utf-8")
    print(json.dumps({"expanded_discovery":groups}))
    counts=Counter()
    for i in range(a.rounds):
        if i:
            token,account=auth()
        for base,group in groups.items():
            folder=root/f"round-{i+1}"/base
            try:
                result=capture(base,group,folder,a.seconds,token,account)
            except Exception as exc:
                result=dict(base=base,status="error",error=type(exc).__name__,reports=[])
            folder.mkdir(parents=True,exist_ok=True)
            (folder/"report.json").write_text(json.dumps(result,default=str,indent=2),encoding="utf-8")
            counts[result["status"]]+=1
            # One horizon for unique sample counts; no aggregation of P&L across models.
            reports=result["reports"]
            print(json.dumps({"expanded_group":base,"round":i+1,"status":result["status"],
                "symbols":result.get("symbols",[]),"rejected":result.get("rejected",[]),
                "pairs":len(result.get("hedge_units",{})),
                "strict_samples":sum(r["counts"].get("samples",0) for r in reports
                    if r["mode"]=="strict_source_filter" and r["horizon_seconds"]==30),
                "consistent_samples":sum(r["counts"].get("samples",0) for r in reports
                    if r["mode"]=="consistent_only" and r["horizon_seconds"]==30),
                "experiments":len(reports)},default=str))
    print(json.dumps({"expanded_summary":dict(counts),"rounds":a.rounds,"trade_enabled":False}))
    return int(not counts["ok"] or counts["error"]>0 or counts["stream_error"]>0)


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({"error":type(exc).__name__}))
        raise SystemExit(1)
