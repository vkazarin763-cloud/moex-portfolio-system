"""Single read-only slot. No dispatch, trading, inference or delivery transport."""
from datetime import datetime, timedelta
from pathlib import Path
import os
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import producer as p
import window as w

MIN = timedelta(minutes=1)
SLOTS = {"1130":"1130","1630":"1630"}


def slot(now):
    local=now.astimezone(w.MSK)
    for label,target in SLOTS.items():
        start=local.replace(hour=int(label[:2]),minute=int(label[2:]),second=0,microsecond=0)
        if start<=local<=start+5*MIN:
            return label,start.replace(minute=int(target[2:]))
    return None


def triggers(now):
    day=now.astimezone(w.MSK).date().isoformat()
    path="workflows/portfolio-readiness.yml/runs?branch=main&event=workflow_dispatch&created="+day+"&per_page=100"
    rows=w.page(w.api(path),"workflow_runs")
    return rows


def unique(now,run_id):
    same=[r for r in triggers(now) if slot(p.stamp(r["created_at"]))==slot(now)]
    if len(same)!=1:
        return False
    r=same[0]
    return (r["id"]==run_id and r["run_attempt"]==1 and r["event"]=="workflow_dispatch"
            and r["head_branch"]=="main" and r["head_repository"]["full_name"]==w.REPO
            and r["path"]==".github/workflows/portfolio-readiness.yml"
            and p.stamp(r["created_at"])<=now)


import zipfile
from io import BytesIO
from collections import Counter

PINS = (
    (53088750006,18381617314,"linked-readiness","b33d0c24e6b2ded14301162cfa8137c019cb010108c52eb7b4746adfc8d08c00"),
    (53089710991,18381667395,"portfolio-filing-diagnostics","71bfbf7ea801ee321f5992ce963d41ed23c3bc464184fd73eb09d97158e939d6"),
)


def read(pin,names):
    run,aid,name,digest=pin
    items=w.page(w.api(f"runs/{run}/artifacts?per_page=100"),"artifacts")
    a,=[a for a in items if a["name"]==name]
    p.require(a["id"]==aid and a["expired"] is False and a["size_in_bytes"]<=p.CAP,"history")
    raw=p.github(f"actions/artifacts/{aid}/zip")
    p.require(len(raw)==a["size_in_bytes"] and p.sha256(raw).hexdigest()==digest,"history")
    with zipfile.ZipFile(BytesIO(raw)) as z:
        result=[]
        for key in names:
            p.require(z.namelist().count(key)==1 and z.getinfo(key).file_size<=p.CAP,"history")
            b=z.read(key)
            result.append(json.loads(b,object_pairs_hook=p.unique) if key.endswith(".json") else int(b))
        return result


def evidence(watch):
    pre,coverage=read(PINS[0],["experimental-preflight.json","analyst-coverage.json"])
    origin,ocr=read(PINS[1],["portfolio-source-run.txt","held-valuation-research.json"])
    p.require(origin==PINS[0][0] and ocr["summary"]["verified_valuations"]==0,"history")
    for obj in (pre,coverage):
        p.require(obj["research_only"] is True and obj["trading_enabled"] is False and obj["rows"],"history")
    rows=pre["rows"]
    key=lambda r:(r["issuer_key"],r["ticker"])
    filings={key(r):r for r in coverage["rows"]}
    p.require(len(filings)==len(coverage["rows"]) and len(set(map(key,rows)))==len(rows),"identity")
    long=[r for r in rows if r["hypothesis"]=="LONG_RESEARCH"]
    watch.update({key(r):filings[key(r)]["stage"] for r in long})
    counts=Counter(filings[key(r)]["stage"] for r in long)
    reasons=("news_snapshot_not_clear","analyst_missing","independent_direction_review_pending",
             "broker_direction_unconfirmed","listing_identity_or_level_unconfirmed",
             "nonqualified_eligibility_pending")
    return dict(asof=pre["observed_at"],screened=len(rows),long_watch=len(long),
                no_quote_pass=sum(r["quote_pass"] is False for r in rows),
                filing_queue={s:counts[s] for s in ("missing_comparable_filing","awaiting_diagnostic_analysis",
                                                   "diagnostic_analysis","primary_analysis")},
                blockers={s:sum(s in r["blocked"] for r in rows) for s in reasons},verified_values=0)


def queue(watch,rows,news):
    by_key={r["issuer_key"]:r["tickers"] for r in rows}
    checks=Counter()
    for (issuer,ticker),stage in watch.items():
        if ticker not in by_key.get(issuer,()):
            checks["identity_unmatched"]+=1
            continue
        checks["matched_watch"]+=1
        if stage=="missing_comparable_filing":
            checks["recheck_filings"]+=1
        if ticker not in news:
            checks["news_uncovered"]+=1
        elif news[ticker]["linked_publications"]:
            checks["review_publications"]+=1
        else:
            checks["zero_publications_not_clearance"]+=1
    return dict(checks)


def current(now,run_id,watch):
    if w.classify(now)!="OPEN":
        return dict(status=w.classify(now))
    if not slot(now):
        return dict(status="off_slot")
    if not unique(now,run_id):
        return dict(status="duplicate_or_untrusted")
    try:
        end,r,a,_,packet=p.verified()
    except ValueError as e:
        reason=str(e)
        allowed={"expired run","partial","digest","scope","source age","payload age","latest","artifact count",
                 "changed during download","workflow version","news time","ticker coverage","artifact","run time","groups"}
        return dict(status=reason if reason in allowed else "invalid_source")
    through=slot(now)[1]+40*MIN
    if end<now or slot(end)!=slot(now) or not unique(end,run_id):
        return dict(status="late_or_duplicate")
    if p.oldest(r,packet)+w.AGE<through:
        return dict(status="expires_before_slot_end")
    rows=packet["rows"]
    news=packet["sources"]["news"]["coverage"]
    return dict(status="limited_research_only",run=r["id"],attempt=r["run_attempt"],
                artifact=a["id"],digest=a["digest"],through=through.isoformat(),
                watch_queue=queue(watch,rows,news),groups=len(rows),news_review=sum(x["linked_publications"]>0 for x in news.values()),
                financial_inputs_unchanged=sum(x["financial_inputs_changed"] is False for x in rows))


def main():
    report=dict(admissions=0,ai_calls=0,drafts=0,ledger="untouched",
                independent_review="unverified",provider_refresh="disabled_quota_unverified")
    watch={}
    try:
        report["historical_only"]=evidence(watch)
    except Exception:
        report["history"]="missing_or_mismatched"
        print(json.dumps(report))
        return 2
    if sys.argv[1:]==["history"]:
        report["status"]="historical_only"
    elif sys.argv[1:]==["slot"]:
        try:
            report.update(current(datetime.now(w.MSK),int(os.environ["GITHUB_RUN_ID"]),watch))
        except Exception:
            report["status"]="metadata_or_source_unavailable"
    else:
        return 2
    print(json.dumps(report,sort_keys=True))
    return 0


if __name__=="__main__":
    sys.exit(main())
