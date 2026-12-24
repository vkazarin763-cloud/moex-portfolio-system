"""Join only prospective PAPER strategy observations to regimes available at entry."""
from datetime import datetime,timedelta
from collections import defaultdict, Counter
from math import isfinite
import argparse,json
from pathlib import Path

def time(s):
    t=datetime.fromisoformat(s)
    if t.tzinfo is None: raise ValueError("timezone required")
    return t

def attribute(snapshots,states):
    usable=[]
    for s in snapshots:
        try:
            if s.get("paper_only") is True and s.get("trading_enabled") is False and s.get("classification_valid") is True:
                obs,end=time(s["as_of"]),time(s["bar_end"])
                if end<=obs:
                    usable.append((obs,s["regime"]))
        except (KeyError,ValueError,TypeError):
            continue
    usable.sort()
    # Deduplicate repeated intraday and final snapshots by exact day and ID.
    events={}
    for state in states:
        if state.get("kind")!="PAPER": continue
        for key,row in state.get("signals",{}).items():
            identity=(state["day"],key)
            rank=time(state["cut"])
            if identity not in events or rank>events[identity][0]:
                events[identity]=(rank,row)
    summary=defaultdict(lambda:dict(closed=0,positive=0,net_rub=0.0,stress_rub=0.0))
    counts=Counter()
    for _,r in events.values():
        status=r.get("status")
        if status!="closed":
            counts[status or "unknown"]+=1
            continue
        try:
            entry,seen=time(r["entry_at"]),time(r["observed_at"])
            if seen>=entry:
                counts["late_closed_excluded"]+=1
                continue
            candidates=[(t,label) for t,label in usable if t<=entry and entry-t<=timedelta(minutes=75)]
            if not candidates:
                counts["no_prior_regime"]+=1
                continue
            regime=candidates[-1][1]
            n,stress=float(r["net"]),float(r["stress"])
            if not all(isfinite(x) for x in (n,stress)): raise ValueError("invalid result")
            k=r["mode"]+"|"+regime
            row=summary[k]; row["closed"]+=1; row["positive"]+=n>0
            row["net_rub"]+=n; row["stress_rub"]+=stress
            counts["attributed"]+=1
        except (ValueError,KeyError,TypeError): counts["invalid_closed"]+=1
    for row in summary.values():
        row["mean_net_rub"]=round(row["net_rub"]/row["closed"],4)
        row["positive_rate"]=round(row["positive"]/row["closed"],4)
        row["sample_status"]="reviewable" if row["closed"]>=20 else "insufficient"
    return dict(paper_only=True,trading_enabled=False,counts=dict(counts),by_strategy_regime=dict(summary),
                limitations="Descriptive paper-only sample; late/missing observations excluded; no automatic activation or ranking from insufficient samples")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--regimes",nargs="*",required=True,type=Path)
    p.add_argument("--states",nargs="*",required=True,type=Path)
    p.add_argument("--output",type=Path,default=Path("regime-attribution.json"))
    a=p.parse_args()
    r=attribute([json.loads(f.read_text()) for f in a.regimes],[json.loads(f.read_text()) for f in a.states])
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False))
    print(json.dumps(r,ensure_ascii=False))
if __name__=="__main__": main()
