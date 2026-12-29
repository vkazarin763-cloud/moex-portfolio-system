"""Multi-asset paper lab, integer kopecks."""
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
from .sessions import MSK, digest, transition
from .bridge import check_support
from .book import START, LIMITS, allocate, correlations, simulate

NAMES = ("control", "v2", "adaptive", "defensive")
INDICES = ("IMOEX", "MCFTR", "RGBITR")


def parse_time(x):
    t = datetime.fromisoformat(x)
    if not t.tzinfo:
        raise ValueError("clock")
    return t.astimezone(timezone.utc)


def stamp(x):
    t = parse_time(x)
    if t > datetime.now(timezone.utc):
        raise ValueError("future clock")
    return t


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


def validate(s, now, signed=False):
    if s.get("api_ok") is not True:
        return "api_failure"
    if not s.get("quote"):
        return "missing_quote"
    q = s["quote"]
    if s["currency"] != "RUB" or s["unit"] != "kopeck/share":
        return "units"
    if q["source"] != ("fixture" if s["mode"] == "synthetic" else "MOEX_ISS"):
        return "source"
    if not 0 <= (now - stamp(q["at"])).total_seconds() <= 180:
        return "stale_or_future_quote"
    if not all(positive(q[k]) for k in ("bid", "ask", "lot", "depth_lots")):
        return "quote"
    if q.get("multiplier", 1) != 1:
        return "unsupported_multiplier"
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
        if s["mode"] == "offline" and e["source"] == "fixture":
            return "fixture_forbidden"
        item = Evidence(e["source"], stamp(e["published"]), stamp(e["received"]),
                        e["reference"], e["hash"])
        if (not item.is_point_in_time_valid(now) or item.retrieved_at < item.published_at
                or (now-item.published_at).total_seconds() > limit
                or not re.fullmatch("[a-f0-9]{64}", item.content_hash)):
            return key + "_invalid"
        evidence.append(item)
    a = s["assessment"]
    if a["direction"] != "LONG" and not (signed and a["direction"]=="SHORT"):
        return "short_disabled_no_borrow_cost_model"
    idea = Assessment(s["symbol"], Direction(a["direction"]), D(str(a["score"])),
                      D(str(a["confidence"])), D(str(a["quality"])), a["thesis"], tuple(evidence))
    return idea


def prepare(s, assets, now, state, signed=False):
    if s.get("api_ok") is not True:
        return "api_failure", {}, {}, None, None
    if s["mode"] == "offline" and (datetime.now(timezone.utc)-now).total_seconds() > 180:
        return "stale_snapshot", {}, {}, None, None
    problem = check_support(s, assets)
    if problem:
        return problem, {}, {}, None, None
    tariff = s.get("tariff")
    if tariff is None and s["mode"] == "synthetic" and "fee_bps" in s:
        rates = [s["fee_bps"]]*2
    elif (tariff and tariff["verified"] is True and tariff["source"]
          and stamp(tariff["at"]) <= now < datetime.fromisoformat(tariff["expires"])
          and (s["mode"] == "synthetic" or tariff["source"] != "fixture")):
        rates = [tariff["buy_bps"], tariff["sell_bps"]]
    else:
        return "unverified_tariff", {}, {}, None, None
    zero_buy = (type(rates[0]) is int and rates[0] == 0 and tariff
                and tariff.get("hash") == digest({k:v for k,v in tariff.items()
                                                if k not in ("verified", "hash")}))
    if not ((zero_buy or positive(rates[0])) and positive(rates[1]) and max(rates) <= 100):
        return "commission", {}, {}, None, None
    ideas, rejected, lots = [], {}, {}
    if any(not a.get("quote") for a in assets.values()):
        return "missing_quote", {}, {k:"missing_quote" for k,a in assets.items() if not a.get("quote")}, None, None
    for k, asset in assets.items():
        if s["mode"] == "offline" and asset.get("assessment", {}).get("symbol") != k:
            return "assessment_identity", {}, {k:"assessment_identity"}, None, None
        item = dict(asset, symbol=k, mode=s["mode"], api_ok=True, regime=s["regime"],
                    unit=s["unit"], currency=s["currency"])
        result = validate(item, now, signed)
        if isinstance(result, str):
            if result.startswith("short_disabled"):
                rejected[k] = result
            else:
                return result, {}, {k: result}, None, None
        else:
            ideas.append(result)
        lots[k] = asset["quote"]["lot"]
    observations = [stamp(a["quote"]["at"]) for a in assets.values()]
    if (max(observations)-min(observations)).total_seconds() > 60:
        return "quote_skew", {}, {}, None, None
    if state.get("lots", lots) != lots:
        return "lot_changed", {}, {}, None, None
    corr = correlations(assets, now, stamp)
    weights, skipped = allocate(ideas, now, corr)
    if signed:
        for idea in ideas:
            if idea.direction == Direction.SHORT and idea.instrument in weights:
                weights[idea.instrument] *= -1
    rejected.update(skipped)
    if not weights and not signed:
        return "no_eligible_long", {}, rejected, corr, None
    state["lots"] = lots
    return None, weights, rejected, corr, rates


def benchmark_clock(assets, observed, now):
    """No forward sampling. Index must precede even the earliest share mark."""
    try:
        mark = parse_time(observed)
        quotes = [parse_time(a["quote"]["at"]) for a in assets.values()]
        age = (now-mark).total_seconds()
        lag = (max(quotes)-mark).total_seconds()
        if (mark <= min(quotes) <= max(quotes) <= now and 0 <= age <= 180
                and lag <= 30 and mark.astimezone(MSK).date() == now.astimezone(MSK).date()):
            return dict(age_s=age, lag_s=lag)
    except (KeyError, TypeError, ValueError, AttributeError):
        pass
    return None


def run(path, db, calls=0, *, exact=None, signed=False):
    start = time.monotonic()
    raw = path if isinstance(path, bytes) else path.read_bytes()
    s = json.loads(raw)
    now = stamp(s["as_of"])
    key = now.isoformat()
    assets = s["assets"] if "assets" in s else {s["symbol"]: s}
    if signed:
        from . import signed as mechanics
        if not exact or s["mode"]!="synthetic" or not s["calendar"]:
            raise ValueError("isolated synthetic mode required")
    joint = signed and "corporate" in s
    version = 6 if joint else 5 if signed else 4 if exact else 3
    identity = [f"lab/{version}", s["mode"], sorted(assets), digest(s.get("calendar"))]
    if not s.get("calendar") and s["mode"] == "synthetic":
        identity.append(key[:10])
    if (s["mode"] not in ("synthetic", "offline") or not 1 <= len(assets) <= 50
            or any(not re.fullmatch("[A-Z0-9]{1,12}", k) for k in assets)):
        raise ValueError("invalid experiment")
    with sqlite3.connect(db, isolation_level=None) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("PRAGMA user_version").fetchone()[0] != version:
            if conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                raise ValueError(f"new lab/{version} database required, legacy DB untouched")
            conn.execute(f"PRAGMA user_version={version}")
        conn.execute("CREATE TABLE IF NOT EXISTS events(t TEXT PRIMARY KEY, raw BLOB, state TEXT, report TEXT)")
        for operation in ("UPDATE", "DELETE"):
            conn.execute(f"CREATE TRIGGER IF NOT EXISTS deny_{operation} BEFORE {operation} "
                         "ON events BEGIN SELECT RAISE(ABORT,'append only'); END")
        duplicate = conn.execute("SELECT raw,report FROM events WHERE t=?", (key,)).fetchone()
        if duplicate:
            if duplicate[0] != raw:
                raise ValueError("immutable timestamp conflict")
            saved = json.loads(duplicate[1])
            if exact:
                saved["duplicate"] = True
            return saved
        last = conn.execute("SELECT t,state,report FROM events ORDER BY t DESC LIMIT 1").fetchone()
        state, previous = {}, {}
        if last:
            state, previous = map(json.loads, last[1:])
            if now <= stamp(last[0]) or state["identity"] != identity:
                raise ValueError("out of order or mixed experiment")
        session, gate = transition(s, assets, now, state, parse_time)
        if session["changed"]:
            previous = {}
        balances = None
        if joint:
            from . import corporate
            for k,pin in state.get("terms",{}).items():
                try:
                    r = s["control_inputs"]["verified"]["rows"][k]
                    if r["recall"] is not False or corporate.terms(r)!=pin:
                        state["loan_review"] = True
                except (KeyError,TypeError,ValueError):
                    state["loan_review"] = True
            if "actions" in state:
                try:
                    if digest(s["corporate"]["events"]) != state["actions"]:
                        state["action_review"] = True
                except (KeyError,TypeError,ValueError):
                    state["action_review"] = True
            if state.get("action_review"):
                gate = "revision_review"
            if state.get("loan_review"):
                gate = "loan_review"
        weights, rejected, corr, rates = {}, {}, None, None
        try:
            if not gate:
                gate, weights, rejected, corr, rates = prepare(s, assets, now, state, signed)
                if signed and not gate:
                    gate = mechanics.gate(s,state,now,parse_time)
                    if joint and not gate:
                        balances = corporate.check(s,state,now)
        except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError):
            gate, weights, rejected, corr, rates = "invalid_input", {}, {}, None, None
        control_weights = weights
        if exact and not gate:
            gate, control_weights = exact(s, state)
            if signed and not gate and any(v<0 and not s["control_inputs"]["verified"]["rows"][k].get("loan")
                                           for k,v in control_weights.items()):
                gate = "loan_locked"
        if not gate and state.get("valued_day") != session["date"]:
            state["valued_day"] = session["date"]
            state["valued_sessions"] = state.get("valued_sessions", 0) + 1
        if not gate and state.get("observed_sessions") and "origin_session" not in state:
            state["origin_session"] = state["observed_sessions"] + state.get("missed", 0)
        elapsed = None
        if "origin_session" in state:
            elapsed = state["observed_sessions"] + state.get("missed", 0) - state["origin_session"]
        session.update(elapsed_since_start=elapsed, observed=state.get("observed_sessions", 0),
                       valued=state.get("valued_sessions", 0), missed_total=state.get("missed", 0))
        rows = {}
        for m in NAMES:
            old = state.setdefault(m, [START, {}, START, 0, 0])
            if gate or m == "v2":
                rows[m] = blocked("uncalibrated" if m == "v2" else gate)
                rows[m].update(risk_cost=None,cash_rub=old[0]/100, shares=old[1],
                               last_drawdown=old[3], turnover=old[4]/START)
            elif signed:
                rows[m],state[m] = mechanics.simulate(m,old,assets,control_weights if m=="control" else weights,
                    previous.get("models",{}).get(m),now,rates,s["regime"]=="stress",parse_time,s,state,balances)
            else:
                rows[m], state[m] = simulate(m, old, assets, control_weights if m == "control" else weights,
                    previous.get("models", {}).get(m), now, rates, s["regime"] == "stress", stamp)
            rows[m]["model_version"] = m + ("/6" if joint else "/5" if signed else "/3")
        if signed and not gate:
            mechanics.checkpoint(state,s)
            if joint:
                instruments = s["control_inputs"]["verified"]["rows"]
                state["ids"] = {k:r["isin"] for k,r in instruments.items()}
                state["terms"] = {k:corporate.terms(r) for k,r in instruments.items() if "loan" in r}
                state["actions"] = digest(s["corporate"]["events"])
        state["identity"] = identity
        clocks = {}
        returns = dict.fromkeys((*INDICES, "cash"))
        if not isinstance(gate, str):
            state.setdefault("origin", key)
            b = s.get("indices", {})
            if (isinstance(b, dict) and b.get("at") == s["as_of"] and
                    b.get("source") == ("fixture" if s["mode"] == "synthetic" else "MOEX_ISS") and b.get("unit") == "points"):
                for i in INDICES:
                    if s["mode"] == "offline":
                        clock = benchmark_clock(assets, b.get("observed", {}).get(i), now)
                        if not clock:
                            continue
                        clocks[i] = clock
                    if positive(b.get(i)):
                        if state["origin"] == key:
                            state[i] = b[i]
                        elif state.get(i):
                            returns[i] = b[i]/state[i]-1
            if key != state["origin"]:
                returns["cash"] = 0
        report = dict(version="paper-lab/3", session=session, initial_rub=100000, mode=s["mode"], as_of=key, start=state.get("origin"),
                      evidence_sha256=hashlib.sha256(raw).hexdigest(), models=rows, benchmarks=returns, benchmark_clock=clocks,
                      calendar_sha256=identity[3], source_status=s.get("main_cycle", {}).get("status"),
                      source_sha256=s.get("main_cycle", {}).get("sha256"),
                      missing_quotes=sorted(k for k,a in assets.items() if not a.get("quote")),
                      correlation=corr, limits=LIMITS, rejected=rejected, symbols=len(assets),
                      baseline="construct_target_only", ranked_weights={k:float(v) for k,v in weights.items()},
                      resources=dict(bytes=len(raw), external_calls=calls,
                      quote_age_limit_s=180, elapsed_ms=round((time.monotonic()-start)*1000, 3)))
        if exact:
            from .control import MODEL
            report.update(version=f"paper-lab/{version}", baseline=MODEL, duplicate=False)
            rows["control"]["model_version"] = MODEL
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
