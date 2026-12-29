"""Internal subprocess. Only import one staged source tree per interpreter."""
import json
import os
from pathlib import Path
import sys


def offline(event,args):
    if event.startswith("socket.") or event in {
            "subprocess.Popen","os.system","os.posix_spawn","os.exec","os.fork"}:
        raise RuntimeError("offline")


def check(ok):
    if not ok:
        raise ValueError("contract")


def experimental():
    from unified.__main__ import run
    for i in (1,2,3,3):
        result=run(Path("private"),i)
        check(result==dict(schema="paper-aggregate/1",status="offline_checked",
                           trading_enabled=False,open_count=41,closed_count=0,new_fills=0))


def strict():
    from portfolio_engine.tests.test_paper import Paper,cycle
    case=Paper()
    case.setUp()
    # Missing independent financial proof must not create a position.
    rejected,_=cycle(case.book,case.market,case.inputs,case.news,case.now,True,financial=())
    check(not rejected["fills"])
    check(len(case.step()["fills"])==1)


def signed():
    from portfolio_lab.test_joint import packet
    from portfolio_lab import experiment,corporate
    import sqlite3
    db=Path("signed-v6.sqlite")
    control=Path(os.environ["CONTROL_SOURCE"])

    def step(s):
        r=experiment.synthetic(json.dumps(s).encode(),db,control,True)
        check(r["journal"]=="paper-lab/6" and r["executable"] is False)
        return r

    for i in (0,1):
        check(step(packet(20,i))["status"]=="synthetic_only")
    with sqlite3.connect(db) as conn:
        old=json.loads(conn.execute("SELECT state FROM events ORDER BY t DESC LIMIT 1").fetchone()[0])
    conn.close()
    s=packet(22,1)
    for m in corporate.MODELS:
        fs=old[m][5]["deliveries"]
        s["corporate"]["books"][m]["settled"]=[corporate.digest(f) for f in fs]
    r=step(s)["models"]["control"]["risk_cost"]
    check(r["payable_kop"]>0 and r["receivable_kop"]>0 and r["borrow_kop"]>0)
    check(step(s)["duplicate"])


def mixed():
    from portfolio_lab import experiment as e, futures
    result=futures.demo_run(Path.cwd(),Path(os.environ["CONTROL_SOURCE"]),
                            e.short_example,e.run,e.exact_weights)
    check(result["version"]=="mixed-v2" and result["real_eligible"]==0
          and not result["trade_enabled"] and result["steps"][3]["action"]=="clear"
          and result["steps"][-1]["action"]=="closed")
    from portfolio_lab.test_futures import opened,event
    _,gap=futures.transition(opened(),event(0,day=2))
    check(gap["nav"] is None and gap["reason"]=="clearing_missing")


def swing():
    from swing_bot.observe import preflight
    for day,status in (("2026-12-31","CLOSED"),("2027-01-07","UNKNOWN")):
        r=preflight(day)
        check(not r["trade_enabled"] and not r["entry_eligible"] and r["status"]==status)


def quota():
    from portfolio_lab import finam_source as f

    class Fixture(f.Reader):
        def _request(self,method):
            if method=="session":
                return dict(token="fixture")
            check(method=="usage")
            return dict(quotas=self.rows)

    reader=Fixture()
    reader.rows=[]
    try:
        reader.connect()
    except f.Blocked:
        check(reader.quota_reason=="missing_method")
    else:
        raise ValueError("quota")
    reader=Fixture()
    reader.rows=[dict(name=k,limit="200",remaining="200") for k in f.ALIASES
                 if k.split(".")[1][0].islower()]
    reader.connect()
    check(reader.quota_reason=="local_deadline" and reader.missing_reset==5)


if __name__=="__main__":
    sys.addaudithook(offline)
    mode,source=sys.argv[1:]
    sys.path.insert(0,source)
    modes=dict(experimental=experimental,strict=strict,signed=signed,mixed=mixed,swing=swing,quota=quota)
    modes[mode]()
    print("checked")
