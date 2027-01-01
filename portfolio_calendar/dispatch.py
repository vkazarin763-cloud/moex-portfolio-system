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
SLOTS = {"0730":"0730","1110":"1130","1130":"1130",
         "1600":"1630","1630":"1630","2130":"2130"}


def slot(now):
    local=now.astimezone(w.MSK)
    for label,target in SLOTS.items():
        start=local.replace(hour=int(label[:2]),minute=int(label[2:]),second=0,microsecond=0)
        if start<=local<=start+(5 if label==target else 1)*MIN:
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


def summary(now):
    count=0
    for r in triggers(now):
        pair=slot(p.stamp(r["created_at"]))
        if not pair or pair[0] not in ("1130","1630") or r["conclusion"]!="success":
            continue
        if r["run_attempt"]!=1 or r["head_sha"]!=os.environ["GITHUB_SHA"]:
            continue
        jobs=w.page(w.api(f"runs/{r['id']}/attempts/1/jobs?per_page=100"),"jobs")
        if w.skip_jobs(jobs)==(True,True) and any(
            s["name"]=="limited-source-verified-v1" and s["conclusion"]=="success"
            for j in jobs if j["name"]=="calendar_gate" for s in j["steps"]):
            count+=1
    return count


def refresh(target,now,quota):
    # Trusted caller only. No provider quota reader configured in Actions.
    if not (quota and quota.get("slot")==target.isoformat()
            and quota.get("complete_budget_verified") is True
            and now-MIN<=p.stamp(quota["known_at"])<=now
            and p.stamp(quota["expires_at"])>=target):
        return dict(status="quota_unknown")
    return dict(status="refresh_required_dry_run",slot=target.isoformat())


def dispatch(now,run_id,quota=None):
    calendar=w.classify(now)
    if calendar in ("UNKNOWN","CLOSED"):
        return dict(status=calendar)
    if not slot(now):
        return dict(status="off_slot")
    label,target=slot(now)
    if not unique(now,run_id):
        return dict(status="duplicate_or_untrusted")
    if label=="0730":
        _,groups=p.reference()
        return dict(status="local_baseline_only",issuer_groups=len(groups))
    if label=="2130":
        try:
            observed=summary(now)
        except Exception:
            observed="unknown"
        return dict(status="summary_only",limited_runs=observed,fresh_ledger="unavailable",delivery="disabled")
    p.require(calendar=="OPEN","calendar")
    prep=label!=target.strftime("%H%M")
    try:
        end,r,a,_,packet=p.verified()
    except ValueError as e:
        # Never refresh over failed, partial, ambiguous or in-flight evidence.
        if prep and str(e)=="expired run":
            end=datetime.now(w.MSK)
            p.require(now<=end and slot(end)==(label,target),"delayed")
            return refresh(target,end,quota)
        raise
    p.require(now<=end and slot(end)==(label,target),"delayed")
    through=target+40*MIN
    since=p.oldest(r,packet)
    if since+w.AGE<through:
        return refresh(target,end,quota) if prep else dict(status="expires_before_end")
    return dict(status="reuse_recheck_required" if prep else "limited_research",
                run=r["id"],attempt=r["run_attempt"],artifact=a["id"],digest=a["digest"],
                earliest=since.isoformat(),through=through.isoformat(),groups=len(packet["rows"]))


def main():
    try:
        result=dispatch(datetime.now(w.MSK),int(os.environ["GITHUB_RUN_ID"]))
    except Exception:
        result=dict(status="source_unavailable")
    print(json.dumps(dict(result,ai_calls=0,ledger="untouched")))
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"],"a") as out:
            print("status="+result["status"],file=out)


if __name__=="__main__":
    main()
