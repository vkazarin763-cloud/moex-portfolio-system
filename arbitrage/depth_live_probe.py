"""Single bounded read-only Finam proof-of-units diagnostic and parallel paper capture."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import time

from arbitrage.depth_research import inspect_top
from arbitrage.expanded_research import auth, request, spec
from arbitrage.continuous import run

SYMBOLS=("SBERF","SRH7","SRM7","GAZPF","GZH7","GZM7")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=120)
    args=parser.parse_args()
    if not 30<=args.seconds<=180:
        parser.error("30–180 seconds")
    args.root.mkdir(exist_ok=False)
    report=dict(research_only=True,trade_enabled=False,depth_units_verified=False,
                captured_at=datetime.now(timezone.utc).isoformat(),instruments={})
    token,account=auth()
    for ticker in SYMBOLS:
        symbol=ticker+"@RTSX"
        result={"snapshots":[]}
        report["instruments"][symbol]=result
        try:
            meta,_=request("/v1/assets/"+symbol+"?account_id="+account, token=token)
            size,_=spec(symbol,meta,ticker in ("SBERF","GAZPF"),time.time_ns()//1000000)
            result["contract_size"]=size
        except Exception as exc:
            result["error"]=type(exc).__name__
            continue
        for _ in range(3):
            try:
                payload,rtt=request("/v1/instruments/"+symbol+"/orderbook",token=token)
                result["snapshots"].append(dict(inspect_top(symbol,payload,size),rtt_ms=rtt,
                    observed_at=datetime.now(timezone.utc).isoformat()))
            except Exception as exc:
                result["snapshots"].append(dict(error=type(exc).__name__))
            time.sleep(.2)
    (args.root/"depth-audit.json").write_text(json.dumps(report,indent=2))
    print("DEPTH AUDIT",json.dumps(report),flush=True)
    run(args.root,args.seconds,depth_research=True)
    for p in sorted(args.root.glob("vps-stream-*/forward/report.json")):
        data=json.loads(p.read_text())
        print("PARALLEL PAPER",json.dumps(dict(status=data["status"],strict_rows=data["strict_rows"],
            trade_enabled=data["trade_enabled"],depth_research=data.get("depth_research"))),flush=True)
if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        print("PROBE ERROR",type(exc).__name__,flush=True)
        raise SystemExit(1)
