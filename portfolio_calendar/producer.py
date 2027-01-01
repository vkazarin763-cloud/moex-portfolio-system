"""Read-only main producer selection. Never extract a ZIP to the workspace."""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import re
import stat
import subprocess
import sys
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
from window import REPO, api, classify, page, AGE

WF = "portfolio-research-scheduled.yml"
PATH = ".github/workflows/"+WF
BLOB = "8a0deac6cbf99c1ff03634535a91b3e255201172"
CAP = 8*1024*1024


def require(ok, code):
    if not ok:
        raise ValueError(code)


def stamp(s):
    d=datetime.fromisoformat(s.replace("Z","+00:00"))
    require(d.utcoffset() is not None,"timezone")
    return d


def unique(pairs):
    obj=dict(pairs)
    require(len(obj)==len(pairs),"duplicate")
    return obj


def github(path):
    return subprocess.check_output(["gh","api","repos/"+REPO+"/"+path],
                                   timeout=30,stderr=subprocess.DEVNULL)


def select(runs, now, *, inspect_old=False, path=PATH):
    rows=runs["workflow_runs"]
    require(0 < len(rows) == min(100,runs["total_count"]), "run page")
    numbers=[r["run_number"] for r in rows]
    require(all(type(i) is int and i>0 for i in numbers) and
            numbers==sorted(set(numbers),reverse=True),"order")
    r=rows[0]
    require(type(r["id"]) is int and r["id"]>0 and r["path"]==path and
            r["repository"]["full_name"]==r["head_repository"]["full_name"]==REPO and
            r["head_branch"]=="main" and re.fullmatch("[0-9a-f]{40}",r["head_sha"]) and
            r["event"] in ("schedule","workflow_dispatch","push"),"origin")
    require(r["status"]=="completed" and r["conclusion"]=="success" and
            type(r["run_attempt"]) is int and r["run_attempt"]==1,"latest")
    require((inspect_old or now-AGE <= stamp(r["created_at"])) and stamp(r["created_at"]) <= stamp(r["updated_at"]) <= now,"run time")
    return r


def artifact(run, listing, name="current-market-cycle"):
    items=[a for a in page(listing,"artifacts") if a["name"]==name]
    require(len(items)==1,"artifact count")
    a=items[0]
    require(type(a["id"]) is int and a["id"]>0 and a["expired"] is False and
            a["workflow_run"]["id"]==run["id"] and a["workflow_run"]["head_sha"]==run["head_sha"]
            and a["workflow_run"]["head_branch"]=="main" and
            0<a["size_in_bytes"]<=CAP and re.fullmatch("sha256:[a-f0-9]{64}",a["digest"])
            and stamp(run["created_at"])<=stamp(a["created_at"])<=stamp(run["updated_at"]),"artifact")
    return a


def newest(now):
    r=select(api("workflows/"+WF+"/runs?branch=main&per_page=100"),now,inspect_old=True)
    meta=json.loads(github("contents/"+PATH+"?ref="+r["head_sha"]))
    require(meta["sha"]==BLOB,"workflow version")
    a=artifact(r,api(f"runs/{r['id']}/artifacts?per_page=100"))
    require(stamp(r["created_at"])>=now-AGE,"expired run")
    return r,a


def unpack(raw,digest):
    require(len(raw)<=CAP and "sha256:"+sha256(raw).hexdigest()==digest,"digest")
    with zipfile.ZipFile(BytesIO(raw)) as z:
        require(sorted(z.namelist())==["current_market_cycle.json","current_market_cycle.md"],"layout")
        for f in z.infolist():
            require(f.file_size<=16*1024**2 and not stat.S_ISLNK(f.external_attr>>16),"member")
        body=z.read("current_market_cycle.json")
    return body,json.loads(body,object_pairs_hook=unique,parse_constant=lambda _:require(False,"number"))


def reference():
    base=Path("pinned/portfolio_engine/data")
    raw=(base/"public_research_checkpoint_2026_12_20.json").read_bytes()
    require(sha256(raw.rstrip(b"\n")).hexdigest()=="4e3033d28c8ad06be66028036422803c6e86f8183f12d615abf18411e0dead01","checkpoint")
    c=json.loads(raw)
    pins={k:c["source_sha256"][k] for k in ("identity","market_packet")}
    pins.update(versioned_checkpoint=sha256(raw).hexdigest(),
                baseline=sha256((base/"research_baseline_2026_12_19.json").read_bytes()).hexdigest())
    return pins,{g["issuer_key"]:g["tickers"] for g in c["identity"]["issuer_groups"]}


def validate(p, now, pins, groups):
    require(p["status"]=="complete_within_limited_source_scope" and p["research_only"] is True
            and p["trading_enabled"] is False and p["financial_baseline_updated"] is False
            and p["source_sha256"]==pins,"scope")
    seen=stamp(p["observed_at"])
    require(now-AGE<=seen<=now,"payload age")
    s=p["sources"]
    require(set(s)=={"listing","macro","disclosures","news","primary_cashflow"} and
            all(v["status"]=="complete" for v in s.values()),"partial")
    for k in ("listing","macro"):
        require(now-AGE<=stamp(s[k]["observed_at"])<=seen,"source age")
    n=s["news"]
    end=stamp(n["end"])
    require(now-AGE<=end<=seen and end-stamp(n["start"])==timedelta(days=7),"news time")
    coverage=n["coverage"]
    require(len(groups)==len(p["rows"])==len(coverage)>0 and
            {r["issuer_key"]:r["tickers"] for r in p["rows"]}==groups,"groups")
    matched=set()
    for r in p["rows"]:
        names=set(r["tickers"]).intersection(coverage)
        require(len(names)==1 and not matched.intersection(names) and
                r["financial_inputs_changed"] is False,"ticker coverage")
        matched.update(names)
        values=coverage[next(iter(names))]
        for key in ("linked_publications","reporting_or_operations_candidates","tagged_disclosure_watches"):
            require(type(values[key]) is int and values[key]>=0,"news counts")
    return seen


TARGETS=("NVTK","MTSS","PLZL","YDEX","X5")


def clocks(packet):
    rows=packet["sources"]["disclosures"]["rows"]
    require(len(rows)==len(TARGETS) and {r["ticker"] for r in rows}==set(TARGETS),"scope")
    times=[]
    for row in rows:
        require(row["status"]=="index_observed" and row["verified_new_report"] is False,"partial")
        at=stamp(row["observed_at"])
        require(at<=stamp(packet["observed_at"]),"source age")
        times.append(at)
    return times


def oldest(run, packet):
    """For already authenticated handoff inputs only; never fetch or authorize."""
    sources=packet["sources"]
    return min(stamp(run["created_at"]),stamp(packet["observed_at"]),
                 stamp(sources["listing"]["observed_at"]),stamp(sources["macro"]["observed_at"]),
                 stamp(sources["news"]["end"]),*clocks(packet))


def verified():
    now=datetime.now(timezone.utc)
    require(classify(now)=="OPEN","calendar")
    r,a=newest(now)
    raw=github(f"actions/artifacts/{a['id']}/zip")
    require(len(raw)==a["size_in_bytes"],"archive size")
    body,p=unpack(raw,a["digest"])
    pins,groups=reference()
    require(newest(datetime.now(timezone.utc))==(r,a),"changed during download")
    now=datetime.now(timezone.utc)
    seen=validate(p,now,pins,groups)
    require(classify(now)=="OPEN" and stamp(r["created_at"])<=seen and
            seen<stamp(a["created_at"])+timedelta(seconds=1),"capture")
    return now,r,a,body,p
