"""Offline one-name paper pilot, integer kopecks."""
import argparse
import hashlib
import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path
from zipfile import ZipFile

from portfolio_engine.models import Assessment, Direction, Evidence
from portfolio_engine.portfolio_manager import construct_target

NAMES = ("control", "v2", "adaptive", "defensive")
START = 10_000_000
INDICES = ("IMOEX", "MCFTR", "RGBITR")


def stamp(x):
    t = datetime.fromisoformat(x)
    if not t.tzinfo or t > datetime.now(timezone.utc):
        raise ValueError("clock")
    return t.astimezone(timezone.utc)


def blocked(reason):
    return dict(status="blocked", reason=reason, net_pnl_rub=None,
                max_drawdown=None, turnover=None, simulated_delta=0)


def archive(path):
    with ZipFile(path) as z:
        raw = z.read("portfolio-stress.json")
        stress = json.loads(raw)
        strict = None
        if "quote-synchronization.json" in z.namelist():
            data = z.read("quote-synchronization.json")
            raw += data
            q = json.loads(data)
            if q["source_observed_at"] != stress["source_observed_at"]:
                raise ValueError("archive clocks differ")
            strict = int(q["summary"]["strict_quote_at_cycle"])
    return dict(mode="archive_diagnostic", evidence_sha256=hashlib.sha256(raw).hexdigest(),
                as_of=stamp(stress["source_observed_at"]).isoformat(),
                positions=int(stress["position_count"]), strict=strict,
                stale=len(stress["stale_tickers"]), started=False,
                models={m: blocked("no_verified_joint_snapshot") for m in NAMES})


def positive(n):
    return type(n) is int and 0 < n <= 10**14


def validate(s, now):
    if s.get("api_ok") is not True:
        return "api_failure"
    if not s.get("quote"):
        return "missing_quote"
    q = s["quote"]
    if s["currency"] != "RUB" or s["unit"] != "kopeck/share":
        return "units"
    if not positive(s["fee_bps"]) or s["fee_bps"] > 100:
        return "commission"
    if q["source"] != ("fixture" if s["mode"] == "synthetic" else "MOEX_ISS"):
        return "source"
    if not 0 <= (now - stamp(q["at"])).total_seconds() <= 180:
        return "stale_or_future_quote"
    if not all(positive(q[k]) for k in ("bid", "ask", "lot", "depth_lots")):
        return "quote"
    if not q["bid"] <= q["ask"] <= q["bid"] * 1.005:
        return "spread"
    if s["regime"] not in ("normal", "stress"):
        return "regime"
    if not positive(s["volatility_bps"]) or s["volatility_bps"] > 5000:
        return "volatility"
    evidence = []
    for key, limit in (("report", 180*86400), ("news", 86400),
                       ("regime", 900), ("assessment", 900)):
        e = s["evidence"][key]
        if e["status"] != "verified":
            return key + "_unverified_or_revised"
        item = Evidence(e["source"], stamp(e["published"]), stamp(e["received"]),
                        e["reference"], e["hash"])
        if (not item.is_point_in_time_valid(now) or item.retrieved_at < item.published_at
                or (now-item.published_at).total_seconds() > limit
                or not re.fullmatch("[a-f0-9]{64}", item.content_hash)):
            return key + "_invalid"
        evidence.append(item)
    a = s["assessment"]
    if a["direction"] != "LONG":
        return "short_disabled_no_borrow_cost_model"
    idea = Assessment(s["symbol"], Direction.LONG, D(str(a["score"])),
                      D(str(a["confidence"])), D(str(a["quality"])), a["thesis"], tuple(evidence))
    target = construct_target([idea], now)
    return target.positions[0].weight if target.positions else "quality_gate"


def fee(amount, rate):
    return (amount * rate + 9999) // 10000


def step(model, old, s, gate, previous):
    if model == "v2" or isinstance(gate, str):
        return blocked("uncalibrated" if model == "v2" else gate), old
    cash, qty, peak, worst, volume = old or [START, 0, START, 0, 0]
    q, rate = s["quote"], s["fee_bps"]
    lot = q["lot"]
    delta = 0
    if previous and previous["status"] == "planned" and stamp(q["at"]) > stamp(previous["at"]):
        change = previous["target_shares"] - qty
        amount = abs(change) * (q["ask"] if change > 0 else q["bid"])
        if (abs(change) <= lot*q["depth_lots"] and
                (change <= 0 or (amount + fee(amount, rate) <= cash and
                 (qty+change)*q["ask"]*10 <= cash + qty*q["bid"]))):
            cash -= (amount if change > 0 else -amount) + fee(amount, rate)
            qty += change
            volume += amount
            delta = change
    equity = cash + qty*q["bid"] - fee(qty*q["bid"], rate)
    peak = max(peak, equity)
    worst = max(worst, 1-equity/peak)
    stress = s["regime"] == "stress"
    cap = {"control": gate, "adaptive": D(0) if stress else gate,
           "defensive": D(0) if stress else gate/2}[model]
    target = int(equity*cap) // (lot*q["ask"]) * lot
    row = dict(status="planned", reason=model+"_"+s["regime"], at=stamp(s["as_of"]).isoformat(),
               target_shares=target, simulated_delta=delta, cash_rub=cash/100,
               net_pnl_rub=(equity-START)/100, max_drawdown=worst,
               turnover=volume/START, shock_minus30_rub=-qty*q["bid"]*.003)
    return row, [cash, qty, peak, worst, volume]


def run(path, db):
    start = time.monotonic()
    raw = path.read_bytes()
    s = json.loads(raw)
    now = stamp(s["as_of"])
    key = now.isoformat()
    if s["mode"] not in ("synthetic", "offline") or not re.fullmatch("[A-Z0-9]{1,12}", s["symbol"]):
        raise ValueError("invalid experiment")
    with sqlite3.connect(db, isolation_level=None) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS events(t TEXT PRIMARY KEY, raw BLOB, state TEXT, report TEXT)")
        for operation in ("UPDATE", "DELETE"):
            conn.execute(f"CREATE TRIGGER IF NOT EXISTS deny_{operation} BEFORE {operation} "
                         "ON events BEGIN SELECT RAISE(ABORT,'append only'); END")
        conn.execute("BEGIN IMMEDIATE")
        duplicate = conn.execute("SELECT raw,report FROM events WHERE t=?", (key,)).fetchone()
        if duplicate:
            if duplicate[0] != raw:
                raise ValueError("immutable timestamp conflict")
            return json.loads(duplicate[1])
        last = conn.execute("SELECT t,state,report FROM events ORDER BY t DESC LIMIT 1").fetchone()
        state, previous = {}, {}
        if last:
            state, previous = map(json.loads, last[1:])
            if now <= stamp(last[0]) or state["identity"] != [s["mode"], s["symbol"]]:
                raise ValueError("out of order or mixed experiment")
        try:
            gate = validate(s, now)
            if s["mode"] == "offline" and (datetime.now(timezone.utc)-now).total_seconds() > 180:
                gate = "stale_snapshot"
            if not isinstance(gate, str) and state.get("lot", s["quote"]["lot"]) != s["quote"]["lot"]:
                gate = "lot_changed"
        except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError):
            gate = "invalid_input"
        rows = {}
        for m in NAMES:
            rows[m], state[m] = step(m, state.get(m), s, gate, previous.get("models", {}).get(m))
            rows[m]["model_version"] = m + "/1"
            if state[m] is None:
                state[m] = [START, 0, START, 0, 0]
        state["identity"] = [s["mode"], s["symbol"]]
        returns = dict.fromkeys((*INDICES, "cash"))
        if not isinstance(gate, str):
            state["lot"] = s["quote"]["lot"]
            state.setdefault("origin", key)
            b = s.get("indices", {})
            if (isinstance(b, dict) and b.get("at") == s["as_of"] and
                    b.get("source") == s["quote"]["source"] and b.get("unit") == "points"):
                for i in INDICES:
                    if positive(b.get(i)):
                        if state["origin"] == key:
                            state[i] = b[i]
                        elif state.get(i):
                            returns[i] = b[i]/state[i]-1
            if key != state["origin"]:
                returns["cash"] = 0
        report = dict(version="paper-lab/1", initial_rub=100000, mode=s["mode"], as_of=key, start=state.get("origin"),
                      evidence_sha256=hashlib.sha256(raw).hexdigest(), models=rows, benchmarks=returns,
                      correlation=None, resources=dict(bytes=len(raw), external_calls=0,
                      quote_age_limit_s=180, elapsed_ms=round((time.monotonic()-start)*1000, 3)))
        conn.execute("INSERT INTO events VALUES(?,?,?,?)", (key, raw, json.dumps(state), json.dumps(report)))
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--db")
    group.add_argument("--archive", action="store_true")
    args = parser.parse_args()
    print(json.dumps(archive(args.input) if args.archive else run(args.input, args.db), indent=2))
