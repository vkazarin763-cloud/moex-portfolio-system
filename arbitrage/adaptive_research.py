"""Offline evidence gate for research allocation, never trading authorization.

Recompute experiments from captured rows, do not trust reported P&L totals.
Compare horizons within a pair; never sum competing models as a portfolio.
Only source-time-filtered observations may qualify for further paper research.
"""
import argparse
from collections import defaultdict,Counter
from datetime import datetime,timezone,timedelta
from decimal import Decimal as D
import json
from pathlib import Path

from arbitrage.intraday_research import experiment,quotes,HORIZONS

MSK=timezone(timedelta(hours=3))
MODES=("strict_source_filter","consistent_only")


def day(t):
    return datetime.fromtimestamp(t/1000,MSK).date().isoformat()


def evaluate(blocks,mode,horizon,units):
    trades=[]
    unresolved=0
    samples=0
    days=set()
    counts=Counter()
    for rows in blocks:
        if not rows:
            continue
        days.update(day(r["observed_at_ms"]) for r in rows)
        result=experiment(rows,units,mode,horizon)
        counts.update(result["counts"])
        samples+=result["counts"].get("samples",0)
        trades.extend(result["closed"])
        unresolved+=len(result["unresolved"])
    trades.sort(key=lambda t:t["closed_ms"])
    by_day=defaultdict(list)
    for t in trades:
        by_day[day(t["opened_ms"])].append(t["net_before_carry"])
    net=sum((t["net_before_carry"] for t in trades),D(0))
    equity=peak=drawdown=D(0)
    for t in trades:
        equity+=t["net_before_carry"]
        peak=max(peak,equity)
        drawdown=max(drawdown,peak-equity)
    daily={k:sum(v,D(0)) for k,v in sorted(by_day.items())}
    latest=max(days) if days else None
    holdout=by_day.get(latest,[])
    prior=[v for k,values in by_day.items() if k!=latest for v in values]
    reasons=[]
    if mode!="strict_source_filter":
        reasons.append("consistency_only")
    if len(days)<3 or len(by_day)<3:
        reasons.append("fewer_than_three_trade_days")
    if len(trades)<30 or len(prior)<20 or len(holdout)<5:
        reasons.append("insufficient_closed_trades")
    if unresolved:
        reasons.append("unresolved_positions")
    if net<=0 or not daily or any(v<=0 for v in daily.values()):
        reasons.append("nonpositive_daily_or_total_net")
    # Extra fixed 0.1% reserve is already included by experiment().
    # Funding and exchange fees remain unverified; this is only a research gate.
    if drawdown>max(net,D(0)):
        reasons.append("drawdown_exceeds_net")
    return dict(mode=mode,horizon_seconds=horizon,observed_days=sorted(days),
        blocks=len(blocks),samples=samples,closed=len(trades),unresolved=unresolved,
        wins=sum(t["net_before_carry"]>0 for t in trades),
        net_before_carry=net,average_net_before_carry=net/len(trades) if trades else None,
        max_closed_drawdown=drawdown,daily_net=daily,latest_day=latest,
        latest_day_net=sum(holdout,D(0)),latest_day_closed=len(holdout),
        counts=dict(counts),status="observe_only" if reasons else "paper_research_eligible",
        reasons=reasons,trade_enabled=False)


def select(roots):
    streams=defaultdict(list)
    seen=set()
    intervals=defaultdict(list)
    units_by_pair={}
    rejected=Counter()
    for root in roots:
        for report_path in sorted(Path(root).rglob("report.json")):
            report=json.loads(report_path.read_text(encoding="utf-8"))
            if report.get("status")!="ok":
                rejected[report.get("status","unknown")]+=1
                continue
            if report.get("permission_verified") is not False:
                raise ValueError("unexpected evidence")
            units_map=report["hedge_units"]
            for pair,units in units_map.items():
                if type(units) is not int or units<=0 or not isinstance(pair,str):
                    raise ValueError("invalid units")
                if pair in units_by_pair and units_by_pair[pair]!=units:
                    raise ValueError("inconsistent units across captures")
                units_by_pair[pair]=units
                for mode in MODES:
                    streams.setdefault((pair,mode),[])
            for mode,name in zip(MODES,("strict.jsonl","confirmed.jsonl")):
                path=report_path.parent/name
                if not path.is_file():
                    raise ValueError("missing observations")
                rows=[json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
                groups=defaultdict(list)
                for row in rows:
                    pair=row["pair"]
                    if pair not in units_map:
                        raise ValueError("unknown pair")
                    quotes(row,mode)
                    groups[pair].append(row)
                for pair,subset in groups.items():
                    key=(pair,mode)
                    stamps=[r["observed_at_ms"] for r in subset]
                    if any(a>=b for a,b in zip(stamps,stamps[1:])):
                        raise ValueError("unordered capture")
                    fingerprint=(key,json.dumps(subset,sort_keys=True,separators=(",",":")))
                    if fingerprint in seen:
                        rejected["duplicate_block"]+=1
                        continue
                    lo,hi=stamps[0],stamps[-1]
                    if any(lo<=end and hi>=start for start,end in intervals[key]):
                        raise ValueError("overlapping captures")
                    seen.add(fingerprint)
                    intervals[key].append((lo,hi))
                    streams[key].append(subset)
    models=[]
    for (pair,mode),blocks in sorted(streams.items()):
        for horizon in HORIZONS:
            r=evaluate(blocks,mode,horizon,units_by_pair[pair])
            models.append(dict(pair=pair,hedge_units=units_by_pair[pair],**r))
    selected={}
    for r in models:
        if r["status"]!="paper_research_eligible":
            continue
        old=selected.get(r["pair"])
        # Latest day is a check, not a ranking input; use prior days only.
        score=(r["net_before_carry"]-r["latest_day_net"])/(r["closed"]-r["latest_day_closed"])
        if old is None or score>old[0]:
            selected[r["pair"]]=(score,r["horizon_seconds"])
    return dict(models=models,rejected_blocks=dict(rejected),
        research_selection={k:v[1] for k,v in selected.items()},
        selection_is_not_validated_out_of_sample=True,
        market_regime_verified=False,trade_enabled=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("roots",nargs="+")
    p.add_argument("--output",required=True)
    a=p.parse_args()
    result=select(a.roots)
    with open(a.output,"x",encoding="utf-8") as f:
        json.dump(result,f,default=str,indent=2)
    counts=Counter(r["status"] for r in result["models"])
    reasons=Counter(s for r in result["models"] for s in r["reasons"])
    print(json.dumps({"adaptive_summary":dict(counts),"reasons":dict(reasons),
        "pairs":len(set(r["pair"] for r in result["models"])),
        "research_selection":result["research_selection"],
        "rejected_blocks":result["rejected_blocks"],"trade_enabled":False}))


if __name__=="__main__":
    main()
