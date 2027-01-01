"""Only public GitHub Actions timing and skip evidence. No dispatch."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import window as w
import producer as p
import route

for rid,hour in [(53088750006,7),(53113418073,11),(53145355213,16),(53180942412,21),(53167839424,None)]:
    run=w.api(f"runs/{rid}")
    event="workflow_dispatch" if hour else "schedule"
    assert run["event"]==event and run["head_branch"]=="main" and run["conclusion"]=="success"
    assert run["run_attempt"]==1 and run["workflow_id"]==461639256
    assert run["head_repository"]["full_name"]==w.REPO
    created=p.stamp(run["created_at"]).astimezone(w.MSK)
    start=p.stamp(run["run_started_at"]).astimezone(w.MSK)
    assert created.date().isoformat()=="2027-01-01"
    if hour:
        assert (created.hour,created.minute)==(hour,30)
    jobs=w.page(w.api(f"runs/{rid}/attempts/1/jobs?per_page=100"),"jobs")
    gates=[j for j in jobs if j["name"]=="holiday_gate"]
    linked,=[j for j in jobs if j["name"]=="linked"]
    if hour==7:
        assert not gates and linked["conclusion"]=="success"
        first=linked
    else:
        first,=gates
        assert first["conclusion"]=="success" and linked["conclusion"]=="skipped"
        assert any(s["name"]=="moex-holiday-no-ledger-2027-v1" and s["conclusion"]=="success" for s in first["steps"])
    actual=p.stamp(first["started_at"]).astimezone(w.MSK)
    assert route.route(actual,"external-v1",event,"")=="calendar_skip"
    print("TIMING",rid,event,created.isoformat(),start.isoformat(),actual.isoformat(),linked["conclusion"])
