"""Independent public index observations. Never provide a news or trading packet."""
import json
import os
from pathlib import Path
import sys
from datetime import datetime,timedelta
from io import BytesIO
from zipfile import ZipFile
import re

sys.path.insert(0,str(Path(__file__).resolve().parent))
import producer as p
import window as w

WF="portfolio-public-index.yml"
TARGETS=("NVTK","MTSS","PLZL","YDEX","X5")
NAME="public-index-only"
PIN="5b0d2eb970f4778ab4bac7a4254bd91bbb13c707"
MIN=timedelta(minutes=1)


def prep(at):
    local=at.astimezone(w.MSK)
    if w.classify(local)=="OPEN":
        for h,m in ((11,10),(16,0)):
            start=local.replace(hour=h,minute=m,second=0,microsecond=0)
            if start<=local<=start+2*MIN:
                return start
    return None


def runs():
    return w.api("workflows/"+WF+"/runs?branch=main&per_page=100")


def needed(now,run):
    start=prep(now)
    if not start:
        return "outside_refresh"
    rows=w.page(w.api("workflows/"+WF+"/runs?branch=main&created="+start.date().isoformat()+"&per_page=100"),"workflow_runs")
    same=[r for r in rows if prep(p.stamp(r["created_at"]))==start]
    if len(same)!=1 or same[0]["id"]!=run or same[0]["run_attempt"]!=1 or same[0]["event"]!="workflow_dispatch":
        return "duplicate_or_unknown"
    try:
        _,r,_,_,packet=p.verified()
    except ValueError as exc:
        return "scan" if str(exc)=="expired run" else "producer_untrusted_or_active"
    end=start.replace(hour=start.hour+1,minute=10)
    since=min(p.oldest(r,packet),*clocks(packet))
    return "covered" if since+w.AGE>=end else "scan"


def clocks(packet):
    rows=packet["sources"]["disclosures"]["rows"]
    p.require(len(rows)==len(TARGETS) and {r["ticker"] for r in rows}==set(TARGETS),"scope")
    times=[]
    for row in rows:
        p.require(row["status"]=="index_observed" and row["verified_new_report"] is False,"partial")
        at=p.stamp(row["observed_at"])
        p.require(at<=p.stamp(packet["observed_at"]),"source age")
        times.append(at)
    return times


def collect(start,run,adapter,periods,clock):
    rows=[]
    for ticker in TARGETS:
        p.require(start<=clock()<start+9*MIN,"timeout")
        r=adapter.scan(ticker,adapter.SOURCES[ticker],periods[ticker])
        p.require(r["status"]=="index_observed","partial")
        rows.append(dict(ticker=ticker,observed_at=r["observed_at"],html_sha256=r["html_sha256"],
                         links=r["candidate_count_before_cap"]))
    return dict(schema="public-index/1",pin=PIN,run=run,attempt=1,rows=rows,
                finished=clock().isoformat(),news="unavailable",verified_reports=0)


def check(data,start,run,now):
    p.require(data["schema"]=="public-index/1" and data["pin"]==PIN and data["run"]==run
              and data["attempt"]==1 and data["news"]=="unavailable" and data["verified_reports"]==0,"scope")
    rows=data["rows"]
    p.require(tuple(x["ticker"] for x in rows)==TARGETS,"partial")
    last=start
    for x in rows:
        at=p.stamp(x["observed_at"])
        p.require(last<=at and re.fullmatch("[0-9a-f]{64}",x["html_sha256"])
                  and type(x["links"]) is int and x["links"]>0,"evidence")
        last=at
    end=p.stamp(data["finished"])
    p.require(last<=end<=now and end<start+9*MIN,"timeout")
    return dict(status="indexes_only",news="unavailable",indexes=len(rows),
                links=sum(x["links"] for x in rows),first=rows[0]["observed_at"],last=last.isoformat())


def latest(now):
    r=p.select(runs(),now,path=".github/workflows/"+WF)
    p.require(r["event"]=="workflow_dispatch" and r["head_sha"]==os.environ["GITHUB_SHA"],"origin")
    a=p.artifact(r,w.api(f"runs/{r['id']}/artifacts?per_page=100"),NAME)
    p.require(a["size_in_bytes"]<65536,"size")
    return r,a


def receive(now):
    r,a=latest(now)
    start=prep(p.stamp(r["created_at"]))
    local=now.astimezone(w.MSK)
    p.require(start and start.date()==local.date() and start.hour==local.hour and
              local.replace(minute=30,second=0,microsecond=0)<=local<=local.replace(minute=35,second=0,microsecond=0),"slot")
    raw=p.github(f"actions/artifacts/{a['id']}/zip")
    p.require(len(raw)==a["size_in_bytes"] and "sha256:"+p.sha256(raw).hexdigest()==a["digest"],"digest")
    with ZipFile(BytesIO(raw)) as z:
        p.require(z.namelist()==["indexes.json"] and z.infolist()[0].file_size<16384,"layout")
        data=json.loads(z.read("indexes.json"),object_pairs_hook=p.unique)
    result=check(data,start,r["id"],now)
    p.require(p.stamp(r["created_at"])<=p.stamp(result["first"]) and
              p.stamp(data["finished"])<p.stamp(a["created_at"])+timedelta(seconds=1),"clock")
    p.require(latest(datetime.now(w.MSK))==(r,a),"changed")
    return dict(result,run=r["id"],attempt=1,artifact=a["id"],digest=a["digest"])


def main():
    run=int(os.environ["GITHUB_RUN_ID"])
    clock=lambda:datetime.now(w.MSK)
    now=clock()
    if sys.argv[1:]==["prepare"]:
        status=needed(now,run)
        print(status)
        if status=="scan":
            with open(os.environ["GITHUB_OUTPUT"],"a") as out:
                print("start="+prep(now).isoformat(),file=out)
        return
    p.require(sys.argv[1:]==["collect"] and prep(now)==p.stamp(os.environ["START"]),"late")
    base=Path("pinned/portfolio_engine/data")
    sys.path.insert(0,str(base.resolve()))
    import issuer_disclosure_inventory as adapter
    periods={x["ticker"]:x["report_period_end"] for x in json.loads(
        (base/"research_baseline_2026_12_19.json").read_bytes())["profiles"]}
    data=collect(prep(now),run,adapter,periods,clock)
    print(json.dumps(check(data,prep(now),run,clock())))
    with open("indexes.json","x") as out:
        json.dump(data,out)


if __name__=="__main__":
    try:
        main()
    except Exception:
        raise SystemExit("Public indexes incomplete or stale. No publication.")
