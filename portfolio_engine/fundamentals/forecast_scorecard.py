"""Immutable out-of-sample measurement for public vintages only."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from . import expectations as market
from . import predictive_v2 as v2
from . import public_ingest as nv
from . import sber_disclosure as sb
from .forecast_registry import atomic_new, digest, explicit_decimal, strict_json, parse_clock, parse_day

MIN_PERIODS = 12
MANIFEST_PIN = "dfa86c598b4dbd2d20f2002085acc5713d319c82a4a87fb703986a5d45d746cd"
SOURCES = dict(zip(("V2","NVTK","SBER","DOMRF"), [["73e3db4dbac4eac98bd8a4839a7b12a2b0479ba5","2026-12-26T09:09:03Z"],["2ae8601e0b32de1ee518f292f6e66bb33f030354","2026-12-26T09:15:32Z"],["f92398eac5b0ae33141b6139d75579408f89b5ee","2026-12-26T09:22:32Z"],["dc3a215d6d17349fda23b2314faddf2be7733e52","2026-12-26T09:22:38Z"]], strict=True))
PINS = {"V2": v2.PIN, "NVTK": nv.PIN, "SBER": sb.PIN, "DOMRF": market.DOM_PIN}


def num(x):
    return D(explicit_decimal(x))


def manifest():
    ledger = {}

    def register(source, local, asof, target, base, low, high, **baselines):
        commit, stamp = SOURCES[source]
        start, end = (parse_day(target[k]) for k in ("start","end"))
        registered = parse_clock(stamp)
        if not (parse_clock(asof) <= registered and registered.date() < end and start <= end
                and num(low) <= num(base) <= num(high) and baselines):
            raise ValueError("invalid registration")
        kind = "future_period" if registered.date() < start else "unfinished_nowcast"
        key = digest(target)
        if key in ledger:
            raise ValueError("multiple vintages for one target")
        ledger[key] = dict(source=source, commit=commit, pin=PINS[source], local=local,
                           registered=stamp, asof=asof, target=target, kind=kind,
                           base=base, low=low, high=high, baselines=baselines)

    for f in v2.freeze()["forecasts"]:
        t = dict(f["target"])
        t["start"], t["end"] = t.pop("period_start"), t.pop("period_end")
        register("V2",f["forecast_id"],f["as_of"],t,f["scenarios"]["base"],
                 *f["range"], flat=f["naive_flat"])
    gas = nv.frozen()
    for key, start, end in (("FY2026_nowcast","2026-01-01","2026-12-31"),
                            ("Q1_2027_forecast","2027-01-01","2027-03-31")):
        t = market.target("NVTK","hydrocarbons",gas["scope"],gas["unit"],None,start,end)
        g = gas[key]
        register("NVTK",key,gas["asof"],t,g["base"],g["stress"],g["high"],seasonal=g["seasonal"])
    bank = sb.reviewed()
    for key,start in (("december_nowcast","2026-12-01"),("FY_nowcast","2026-01-01")):
        t = market.target("SBER","net_profit","PAO_RAP_ex_SPOD_conditional","billion","RUB",start)
        b = bank[key]
        register("SBER",key,bank["asof"],t,b["base"],b["stress"],b["high"],
                 seasonal=b["seasonal"],recent=b["recent"])
    housing = market.packet()["forward_group_profit_nowcast"]
    d = housing["fy26_scenarios_mln"]
    t = market.target("DOMRF","net_profit","group_IFRS","million","RUB")
    register("DOMRF","FY2026",housing["as_of"],t,d["base"],d["stress"],d["upside"],
             seasonal=housing["fy26_seasonal_naive_mln"])
    if digest(ledger) != MANIFEST_PIN:
        raise ValueError("registration drift")
    return ledger


def group(row):
    t = row["target"]
    return (row["source"], row["kind"], *(t[k] for k in ("ticker","metric","scope","unit","currency")),
            t["start"][5:],t["end"][5:],parse_clock(row["registered"]).strftime("%m"))


def measure(row, value):
    y = num(value)
    return dict(value=str(y), absolute_error=str(abs(y-num(row["base"]))),
                naive_errors={k:str(abs(y-num(v))) for k,v in row["baselines"].items()},
                inside=num(row["low"]) <= y <= num(row["high"]))


def review(pairs):
    """For each homogeneous cohort require a strict win on MAE vs every baseline."""
    if not pairs:
        return dict(status="insufficient", periods=0, skill=None)
    anchor = pairs[0][0]
    names = set(anchor["baselines"])
    total = D(0)
    naive = {k:D(0) for k in sorted(names)}
    last = None
    hits = 0
    for row, score in sorted(pairs, key=lambda p:p[0]["target"]["start"]):
        start,end = [parse_day(row["target"][k]) for k in ("start","end")]
        if (group(row) != group(anchor) or set(score["naive_errors"]) != names or
                row["kind"] not in ("future_period","unfinished_nowcast") or
                start > end or (last and start <= last) or
                parse_clock(row["registered"]).date() >= end or score != measure(row,score["value"])):
            raise ValueError("invalid or overlapping cohort")
        last = end
        total += num(score["absolute_error"])
        hits += int(score["inside"])
        for k in naive:
            naive[k] += num(score["naive_errors"][k])
    n = len(pairs)
    skill = {k:str(1-total/v) if v else None for k,v in naive.items()}
    status = "insufficient"
    if n >= MIN_PERIODS:
        status = "review_candidate" if naive and all(total < v for v in naive.values()) else "no_advantage"
    return dict(status=status, periods=n, skill=skill, mae=str(total/n), inside_count=hits,
                naive_mae={k:str(v/n) for k,v in naive.items()})


def validate(row, actual, raw, now):
    if (not isinstance(actual.get("locator"),str) or not isinstance(actual.get("url"),str)
            or urlsplit(actual["url"]).username is not None):
        raise ValueError("public URL and locator required")
    if (actual["pin"] != row["pin"] or actual["target"] != row["target"]
            or actual["first_release"] is not True or actual["same_basis"] is not True
            or type(actual["revision"]) is not int or actual["revision"] != 0
            or not actual["locator"].strip() or not 0 < len(raw) <= nv.MAX
            or actual["sha256"] != sha256(raw).hexdigest()):
        raise ValueError("unmatched or unverified actual")
    published, observed = map(parse_clock,(actual["published"],actual["observed"]))
    if not (parse_day(row["target"]["end"]) < published.date()
            and parse_clock(row["registered"]) < published <= observed <= now):
        raise ValueError("publication chronology")
    value = num(actual["value"])
    source = row["source"]
    if source == "V2":
        if actual["url"] in {o["url"] for o in v2.freeze()["observations"]}:
            raise ValueError("prior source reused")
        forecast, = [f for f in v2.freeze()["forecasts"] if f["forecast_id"] == row["local"]]
        v2.score_forecast(v2.freeze(),dict(actual, forecast_id=row["local"],target=forecast["target"],
                          published_at=actual["published"],observed_at=actual["observed"],
                          source_sha256=actual["sha256"]),now)
    elif source == "NVTK":
        a = dict(actual, vintage=row["pin"],target=row["local"],scope=nv.SCOPE,unit=nv.UNIT)
        if num(nv.score(a,raw,now)["value"]) != value:
            raise ValueError("NVTK extraction mismatch")
    elif source == "SBER":
        field = "annual" if row["local"] == "FY_nowcast" else "december"
        if num(sb.score(actual,raw,now)[field]) != value:
            raise ValueError("SBER extraction mismatch")
    elif source == "DOMRF":
        url = urlsplit(actual["url"])
        if (url.scheme != "https" or url.netloc not in ("www.e-disclosure.ru","e-disclosure.ru")
                or url.path != "/portal/event.aspx" or not url.query.lower().startswith("eventid=")
                or not url.query[8:] or url.query.lower() in {
                    urlsplit(x["url"]).query.lower() for x in market.packet()["sources"].values()}):
            raise ValueError("DOMRF source")
        nv.require(nv.extract(raw,False).replace("ё","е"),"дом.рф","мсфо","2026",
                   "чистая прибыль",published.strftime("%d.%m.%Y"))
    else:
        raise ValueError("not a registered forecast")
    return measure(row,actual["value"])


def receipt(ledger, prior, actual, raw, now):
    key = digest(actual["target"])
    if key not in ledger or any(x["key"] == key for x in prior):
        raise ValueError("duplicate or unregistered outcome")
    if prior and now < parse_clock(prior[-1]["recorded"]):
        raise ValueError("backdated registration")
    # Linked results from one disclosure must cite identical bytes and time.
    for old in prior:
        a = old["actual"]
        if a["url"] == actual["url"] and (a["sha256"],a["published"]) != (actual["sha256"],actual["published"]):
            raise ValueError("changed publication")
        if ledger[old["key"]]["source"] == ledger[key]["source"] == "SBER" and a["sha256"] != actual["sha256"]:
            raise ValueError("SBER first release conflict")
    score = validate(ledger[key],actual,raw,now)
    data = dict(previous=prior[-1]["hash"] if prior else digest(ledger), key=key,
                recorded=now.isoformat(), actual=actual, score=score)
    return dict(data,hash=digest(data))


def document(path):
    if not 0 < path.stat().st_size <= nv.MAX:
        raise ValueError("invalid source size")
    return path.read_bytes()


def replay(folder, ledger, now):
    directory = folder/"receipts"
    rows = []
    for i,path in enumerate(sorted(directory.glob("*.json")),1):
        row = strict_json(path.read_bytes())
        when = parse_clock(row["recorded"])
        if path.name != f"{i:06}.json" or when > now:
            raise ValueError("history gap or future intake")
        raw = document(folder/"documents"/sha256_path(row["actual"]["sha256"]))
        if row != receipt(ledger,rows,row["actual"],raw,when):
            raise ValueError("history modified")
        rows.append(row)
    return rows


def sha256_path(value):
    if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("hash")
    return value


def summary(ledger, rows):
    cohorts = defaultdict(list)
    for r in rows:
        item = ledger[r["key"]]
        cohorts[group(item)].append((item,r["score"]))
    groups = [dict(group=list(k),**review(v)) for k,v in cohorts.items()]
    return dict(manifest=ledger, manifest_pin=digest(ledger), registered=len(ledger),
                future=sum(x["kind"]=="future_period" for x in ledger.values()),
                nowcasts=sum(x["kind"]=="unfinished_nowcast" for x in ledger.values()),
                excluded=[dict(kind="reconstructed_consensus",ticker="DOMRF",end="2026-09-30",
                               pin=market.DOM_PIN,reason="not our prospective prediction")],
                scored=len(rows), unique_publications=len({r["actual"]["sha256"] for r in rows}),
                pending=sorted(set(ledger)-{r["key"] for r in rows}), receipts=rows,
                minimum_nonoverlapping_periods=MIN_PERIODS, groups=groups,
                policy="strictly lower MAE vs every registered naive; zero naive MAE blocks review",
                review_candidates=sum(g["status"]=="review_candidate" for g in groups),
                head=rows[-1]["hash"] if rows else digest(ledger),
                status="awaiting_first_disclosures" if not rows else "measurement_only",
                change_weights=False, trading=False)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("directory",type=Path)
    cli.add_argument("output",type=Path)
    cli.add_argument("--actual",type=Path)
    cli.add_argument("--expected-head")
    cli.add_argument("--schema", action="store_true", help="probe 2026-12-25 only, no prices retained")
    args = cli.parse_args()
    if args.output.exists() or args.directory.resolve() in args.output.resolve().parents:
        raise ValueError("fresh report outside journal required")
    ledger = manifest()
    now = datetime.now(timezone.utc)
    rows = replay(args.directory,ledger,now)
    head = rows[-1]["hash"] if rows else digest(ledger)
    if args.expected_head is not None and args.expected_head != head:
        raise ValueError("journal head mismatch")
    if args.actual:
        if args.expected_head is None:
            raise ValueError("provide head from previous report")
        actual = strict_json(args.actual.read_bytes())
        raw = document(args.directory/"documents"/sha256_path(actual["sha256"]))
        row = receipt(ledger,rows,actual,raw,now)
        atomic_new(args.directory/"receipts"/f"{len(rows)+1:06}.json",row)
        rows.append(row)
    report = summary(ledger,rows)
    if args.schema:
        from ..paper.iss_schema_check import probe, FIELDS
        report["schema_only"] = [probe(symbol) for symbol in FIELDS]
        print("schema only", report["schema_only"])
    atomic_new(args.output,report)
    print("scorecard",report["head"],report["registered"],report["scored"],report["review_candidates"])


if __name__ == "__main__":
    main()
