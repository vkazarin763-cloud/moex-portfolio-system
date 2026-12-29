"""One bounded diagnostic or isolated synthetic comparison. Aggregate stdout only."""
import argparse
from collections import Counter
from decimal import Decimal
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time

from . import audit, risk
from .private import workspace
from .__main__ import run, NAMES, START
from .control import MODEL, Snapshot, plan_snapshot, planner, require
from .demo import fixture
from .observe import observe
from .sessions import digest
from . import synthetic_control as demo


def example(step, source):
    with planner(source) as strategy:
        payload = demo.fixture(strategy)
    t = f"2026-12-20T12:0{step}:00+00:00"
    lab = json.loads(json.dumps(fixture(step,tuple(payload["verified"]["rows"])))
                     .replace("2025-01-15T10:", "2026-12-20T12:")
                     .replace("2025-01-15T11:", "2026-12-20T13:"))
    day = t[:10]
    lab["calendar"] = dict(source="fixture",days={day:[day+"T11:00:00Z",day+"T13:00:00Z"]})
    payload = json.loads(json.dumps(payload).replace(demo.AT,t))
    payload.pop("book")
    for k,a in lab["assets"].items():
        q = a["quote"]
        payload["market"]["quotes"][k].update(ask=q["ask"]/100,bid=q["bid"]/100)
        row = payload["verified"]["rows"][k]
        row.update(cfo=500,fcf=400,value_12m=140)
        row["primary"].update(cfo=500,fcf=400)
        a["sector"] = row["sector"]
    lab["control_inputs"] = payload
    lab["control_hash"] = digest(payload)
    return lab


def exact_weights(s, state, source, signed=False):
    try:
        require(s["mode"] == "synthetic" and s["calendar"], "mode")
        payload = s["control_inputs"]
        require(digest(payload) == s["control_hash"] and "book" not in payload, "integrity")
        cash, positions = state.get("control",[START,{}])[:2]
        t = s["as_of"]
        slots = dict(payload,book=dict(at=t,cash=cash,positions=positions))
        require(set(s["assets"]) == set(slots["market"]["quotes"]), "scope")
        for k,a in s["assets"].items():
            q = a["quote"]
            other = slots["market"]["quotes"][k]
            tick = Decimal(str(other["tick"]))
            require(tick > 0 and all(Decimal(str(other[x])) % tick == 0 for x in ("bid","ask")),
                    "tick")
            require(q["at"] == other["at"] and q["lot"] == other["lot"] and
                    all(Decimal(str(other[x]))*100 == q[x] for x in ("bid","ask")), "clock")
        body = dict(schema="exact-control/1",strategy=demo.PIN,units=demo.UNITS,mode="synthetic",
                    universe=sorted(s["assets"]),as_of=t,slots={k:dict(source="fixture",revision=1,
                    as_of=t,payload=v,sha256=digest(v)) for k,v in slots.items()})
        packet = Snapshot.parse(json.dumps(dict(body,sha256=digest(body))).encode())
        with planner(source) as strategy:
            plan = plan_snapshot(packet,strategy)
        targets = plan["targets"]
        if not signed and any(r["direction"] != "LONG" for r in targets.values()):
            return "short_locked", {}
        missing = set(s["assets"])-set(targets)-set(plan["neutral"])
        # A revoked locate is an exit-only risk instruction, never a new strategy weight.
        if signed:
            missing = {k for k in missing if not (
                plan["decisions"][k]["reason"]=="borrow_unverified" and k in state.get("loans",{})
                and positions.get(k,0)<=0)}
        if (not targets and not signed) or missing:
            return "control_incomplete", {}
        return None, {k:Decimal(v["weight"])*(-1 if v["direction"]=="SHORT" else 1) for k,v in targets.items()}
    except (OSError, ImportError, subprocess.CalledProcessError):
        return "control_unavailable", {}
    except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError):
        return "inconsistent_control_packet", {}


def base(mode):
    return dict(schema_version="lab-site/1",mode=mode,status="blocked",control=MODEL,
                duplicate=False,execution=False,benchmarks=None,missed=None,as_of=None,
                limits=dict(github_attempts=4,moex_reads=2,github_deadline_s=24,timeout_s=8),
                models={k:dict(status="blocked",reason="uncalibrated" if k=="v2" else "missing_full_packet",
                               net_pnl_rub=None,risk_cost=None) for k in NAMES})


def short_example(step,source):
    s = example(step,source)
    s["regime"] = "normal"
    s["tariff"].update(buy_bps=0,sell_bps=28,exchange_bps=1)
    s["tariff"]["hash"] = digest({k:v for k,v in s["tariff"].items() if k!="verified"})
    s["assets"]["GAZP"]["assessment"].update(direction="SHORT",thesis="declining cash flow fixture")
    v = s["control_inputs"]["verified"]
    v.update(dividends_complete=True,dividends=[])
    for r in v["rows"].values():
        r.update(multiplier=1)
    r = v["rows"]["GAZP"]
    r.update(cfo=0,fcf=-100,value_12m=50,borrow_apr="0.13",borrow_qty=60)
    r["primary"].update(cfo=0,fcf=-100)
    r["loan"] = dict(symbol="GAZP",isin=r["isin"],source="fixture",verified=True,
                     day_count="ACT/365",margin_verified=True,dividends_complete=True,
                     short_risk_bps=15000,collateral_bps=10000,initial_margin_bps=10000,
                     until="2026-12-23T13:00:00Z",**{"from":demo.AT})
    s["control_hash"] = digest(s["control_inputs"])
    return s


def synthetic(raw, db, source, signed=False):
    def unique(pairs):
        require(len(pairs) == len(dict(pairs)), "duplicate_key")
        return dict(pairs)
    data = json.loads(raw, object_pairs_hook=unique)
    require(data["mode"] == "synthetic" and data["calendar"] and data["assets"], "mode")
    digest(data)
    result = run(raw,db,signed=signed,exact=lambda s,state:exact_weights(s,state,source,signed))
    report = base("synthetic")
    if signed:
        from .signed import public_scenario
        report.update(public_scenario=public_scenario(),book="synthetic_signed",executable=False)
    report.update(calendar_hash=result["calendar_sha256"],journal=result["version"])
    models = report["models"]
    for k,row in result["models"].items():
        models[k] = {f:row[f] for f in ("status","reason","net_pnl_rub","risk_cost","max_drawdown","turnover")}
    active = models["control"]["status"] == "planned"
    report.update(status="synthetic_only" if active else "blocked",duplicate=result["duplicate"],
                  as_of=result["as_of"],source_hash=result["evidence_sha256"],start=result["start"],
                  missed=result["session"]["missed_total"],benchmarks=result["benchmarks"],
                  coverage=dict(total=result["symbols"],admitted=result["symbols"] if active else 0),
                  queue={} if active else {models["control"]["reason"]:result["symbols"]},
                  resources=dict(input_bytes=result["resources"]["bytes"],external_calls=0))
    return report


def diagnostic(args):
    directory = args.private
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    if args.archive:
        data,status = audit.cached(args.archive,directory)
        counts = audit.summary(data)
        exposure = risk.archive(args.archive/"17883740438.zip")
        report = base("archive_diagnostic")
        report.update(as_of=data["observed"],duplicate=status=="unchanged",source=data["pins"],
                      coverage=dict(total=counts["positions"],admitted=0,strict=exposure["strict_subset"]["count"]),
                      queue=counts["priority"],news_end=data["news_end"],news=data["news_status"],
                      historical_risk=dict(stale=exposure["stale"],top3_pct=exposure["top3_pct_of_gross"],
                                           full_sync=False),resources=dict(external_calls=0))
        return report
    symbols = args.observe.split(",")
    require(args.calendar is not None, "calendar_missing")
    require(1 <= len(symbols) <= 50 and len(set(symbols)) == len(symbols)
            and all(s.isascii() and s.isalnum() and s.upper()==s and len(s)<=12 for s in symbols),"symbols")
    with sqlite3.connect(directory/"observations.sqlite") as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS seen(sha TEXT PRIMARY KEY)")
        db.execute("CREATE TABLE IF NOT EXISTS reports(t TEXT PRIMARY KEY, data TEXT)")
        obs = observe(symbols,args.calendar,db)
        report = base("observation")
        report.update(as_of=obs["as_of"],source=obs["github"],market=obs["market"],
                      duplicate=obs["source_status"]=="duplicate_artifact",
                      coverage=dict(total=len(symbols),admitted=0),
                      queue=Counter(reason for r in obs["readiness"].values() for reason in r["reasons"]),
                      resources=dict(github_attempts=obs["github_reads"],moex_reads=obs["moex_reads"]))
        db.execute("INSERT INTO reports VALUES (?,?)",(obs["as_of"],json.dumps(obs)))
        return report


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--private",type=Path,required=True)
    parser.add_argument("--calendar",type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--observe")
    mode.add_argument("--archive",type=Path)
    mode.add_argument("--synthetic",type=Path)
    mode.add_argument("--demo",type=int,choices=(0,1,2))
    mode.add_argument("--short-demo",type=int,choices=(0,1,2))
    mode.add_argument("--joint-synthetic",type=Path)
    mode.add_argument("--short-synthetic",type=Path)
    args = parser.parse_args()
    start = time.monotonic()
    try:
        with workspace(args.private) as args.private:
            if args.archive or args.observe:
                report = diagnostic(args)
            else:
                source = Path(os.environ["CONTROL_SOURCE"]) if os.getenv("CONTROL_SOURCE") else None
                args.private.mkdir(mode=0o700,parents=True,exist_ok=True)
                if args.joint_synthetic:
                    raw = args.joint_synthetic.read_bytes()
                    require("corporate" in json.loads(raw),"joint")
                    report = synthetic(raw,args.private/"signed-v6.sqlite",source,signed=True)
                elif args.short_demo is not None or args.short_synthetic:
                    raw = (args.short_synthetic.read_bytes() if args.short_synthetic else
                           json.dumps(short_example(args.short_demo,source)).encode())
                    require("corporate" not in json.loads(raw),"legacy")
                    report = synthetic(raw,args.private/"signed-v5.sqlite",source,signed=True)
                else:
                    raw = args.synthetic.read_bytes() if args.synthetic else json.dumps(example(args.demo,source)).encode()
                    report = synthetic(raw,args.private/"synthetic-v4.sqlite",source)
        code = 3 if report["status"] == "blocked" else 0
    except Exception:
        # Never include paths, tokens or raw payloads in the public error.
        code = 1
        report = base("invalid_input")
        report.update(status="error",queue={"invalid_source_or_state":1})
    report["elapsed_ms"] = round((time.monotonic()-start)*1000)
    print(json.dumps(report,allow_nan=False))
    raise SystemExit(code)
