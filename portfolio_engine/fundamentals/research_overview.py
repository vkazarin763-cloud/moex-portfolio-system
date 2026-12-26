"""Public-only research digest. No account or quote retrieval. No ledger writes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

from . import expectations as ex
from . import forecast_scorecard as sc
from . import public_ingest as nv
from .forecast_registry import atomic_new, digest, parse_clock, strict_json
from ..paper.forward_event import registration

X5_COMMIT = "81b2dd106e9fb0fe546ca2abfb73e0ab51bee6ed"
X5_PIN = "1c0514010899a0eb7eb4c73d2f076d4caea3c29ab3e8aa02754eac8ed1913a4a"
EXTENDED_PIN = "f40de75cb0c0acf59181a4da9d727a3c6d2809b74d7a28f074692e4c280177fe"
X5_REGISTERED = "2026-12-26T09:42:42Z"
EX_PIN = "b8df3ac89f2fd8c06892ded1a9bc24c37d4cbdc8b614ab687d213135ea8154d4"
ROOT = Path(__file__).resolve().parents[2]/"research/overview"
SECONDARY = dict(commit="a2434f97c865c24c74ba261b5c0bafa3a3c467c2",
                 id="nvtk-finam-secondary-20261226",
                 parent="206c65b45c81703ea129d3937c99e7ae1662954fbadd41be5ad4ca20fbdf2456",
                 status="external_registration_only", independent=False)


def compute(packet):
    march, first, half, third = packet["sources"]
    if (packet["target"] != ex.target("X5","revenue","consolidated_group_pre_IFRS16","million","RUB")
            or any(s["published"] >= packet["asof"][:10] for s in packet["sources"])
            or parse_clock(packet["asof"]) > parse_clock(X5_REGISTERED)):
        raise ValueError("wrong revenue series or chronology")
    q1 = [D(h)-D(q) for h,q in zip(half["h1"],half["q2"],strict=True)]
    rates = [D(first["q1_pct"]),D(half["q2_pct"]),D(third["q3_pct"])]
    for pair,rate in zip((q1,half["q2"],third["q3"]),rates,strict=True):
        a,b = map(D,pair)
        if min(a,b) <= 0 or (100*(a/b-1)).quantize(D("0.1")) != rate:
            raise ValueError("inconsistent quarterly growth")
    if any(abs(D(h)+D(q)-D(n)) > 1 for h,q,n in zip(half["h1"],third["q3"],third["m9"],strict=True)):
        raise ValueError("9M bridge exceeds rounding allowance")
    current,prior = map(D,third["m9"])
    fy = D(half["fy25"])
    residual = fy-prior
    if residual <= 0 or residual != D(packet["q4_prior"]):
        raise ValueError("unmatched prior year")
    for name,rate in (("low",min(rates)),("base",median(rates)),("high",max(rates))):
        if D(packet[name]) != current+residual*(1+rate/100):
            raise ValueError("scenario drift")
    if D(packet["baselines"]["seasonal"]) != current+residual:
        raise ValueError("seasonal baseline")
    growth = 100*(D(packet["base"])/fy-1)
    return dict(registered=X5_REGISTERED,q4_prior_mln=packet["q4_prior"],
                method=packet["method"],growth_pct=str(growth.quantize(D("0.001"))),
                difference_vs_approx_guidance_pp=str((growth-D(third["growth_approx_pct"])).quantize(D("0.001"))),
                market_consensus=None,
                guidance_history=dict(march=march["published"],october=third["published"],
                    revenue_pct=[march["revenue_growth_pct"],"~"+third["growth_approx_pct"]],
                    capex_pct=[march["capex_pct"],"~"+third["capex_approx_pct"]],
                    comparable=False, revision_delta=None, reason=march["basis"]))


def extension():
    raw = (ROOT/"x5-fy26.json").read_bytes()
    if sha256(raw).hexdigest() != X5_PIN:
        raise ValueError("X5 git blob changed")
    packet = strict_json(raw)
    comparison = compute(packet)
    fields = ("target","kind","asof","base","low","high","baselines")
    row = dict({k:packet[k] for k in fields},source="X5",local="FY26",
               pin=sha256(raw).hexdigest(),commit=X5_COMMIT,registered=X5_REGISTERED)
    return row, comparison


def score_x5(row, actual, raw, now):
    # First publication and table extraction require independent human review.
    stamp = parse_clock(actual["published"])
    u = urlsplit(actual["url"])
    if (actual["target"] != row["target"] or actual["pin"] != row["pin"]
            or actual["first_release"] is not True or actual["same_basis"] is not True
            or type(actual["revision"]) is not int or actual["revision"] != 0
            or not actual["locator"].strip() or u.scheme != "https"
            or u.netloc not in ("x5.ru","www.x5.ru") or not u.path.strip("/")
            or not 0 < len(raw) <= nv.MAX or actual["sha256"] != sha256(raw).hexdigest()
            or not parse_clock("2027-01-01T00:00:00+03:00") <= stamp <= parse_clock(actual["observed"]) <= now
            or sc.num(actual["prior_total_revenue"]) != 4642034
            or sc.num(actual["value"]) < 3791522):
        raise ValueError("unverified X5 release")
    return sc.measure(row,actual["value"])


def unique(rows):
    out = {}
    for row in rows:
        key = digest(row["target"])
        if key in out:
            raise ValueError("duplicate target")
        out[key] = row
    return out


def check_sources(refresh):
    if not refresh:
        return dict(mode="last_verified_ci_not_live", run=51926881446,
                    validated=["fy","n1","n9","x5","xpdf"], issuer_list="listed",
                    unavailable={"SBER":"TLS","GMKN":"HTTP 403"})
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(nv.inspect,nv.URLS))
    report = nv.report(rows)
    return dict(mode="live_public_documents_only", status=report["changes"],
                candidates=next((x.get("pending_review") for x in rows if x["key"]=="list"),None),
                retrieved=max(x["retrieved"] for x in rows))


def overview(folder=None, refresh=False, now=None, expected_head=None):
    now = now or datetime.now(timezone.utc)
    old = sc.manifest()
    x, comparison = extension()
    combined = unique([*old.values(),x])
    if digest(combined) != EXTENDED_PIN:
        raise ValueError("extended manifest drift")
    if any(parse_clock(r["registered"]) > now for r in combined.values()):
        raise ValueError("future registration")
    if folder is not None and not folder.is_dir():
        raise ValueError("journal not found")
    previous = sc.replay(folder,old,now) if folder is not None else []
    base = sc.summary(old,previous)
    if expected_head and expected_head != base["head"]:
        raise ValueError("old journal head changed")
    results = {r["key"]:r["score"] for r in previous}
    if folder is not None and (folder/"x5"/"first.json").exists():
        actual = strict_json((folder/"x5"/"first.json").read_bytes())
        if actual["url"] in {s["url"] for s in strict_json((ROOT/"x5-fy26.json").read_bytes())["sources"]}:
            raise ValueError("anchor reused as actual")
        raw = sc.document(folder/"documents"/sc.sha256_path(actual["sha256"]))
        results[digest(x["target"])] = score_x5(x,actual,raw,now)
    expectations = ex.report()
    if digest(expectations) != EX_PIN:
        raise ValueError("expectations drift")
    states = {digest(item["target"]):item for item in expectations["current"]}
    forecasts = []
    for key,row in combined.items():
        t = row["target"]
        channels = states.get(key,{}).get("channels",{})
        internal = channels.get("model",{}).get("value")
        if internal is not None and D(internal) != D(row["base"]):
            raise ValueError("inconsistent model vintages")
        mgmt = channels.get("management",{}).get("value")
        forecasts.append(dict(id=key,source=row["source"],target=t,kind=row["kind"],registered=row["registered"],
                              base=row["base"],bounds=[row["low"],row["high"]],naive=row["baselines"],
                              status="scored" if key in results else "pending",score=results.get(key),
                              consensus=channels.get("consensus",{}).get("value"),
                              management_same_metric=mgmt))
    event = registration()
    if SECONDARY["parent"] != event["registration_sha256"]:
        raise ValueError("unmatched external registration")
    return dict(version=1, research_only=True,trading=False,
                registered_commits={**{k:v[0] for k,v in sc.SOURCES.items()},"X5":X5_COMMIT},
                input_mode="journal_replay" if folder is not None else "frozen_registrations_only",
                pins=dict(sc.PINS,X5=x["pin"],expectations=EX_PIN),
                scorecard=dict(original_pin=sc.MANIFEST_PIN,original_head=base["head"],
                    extended_pin=digest(combined),registered=len(combined),scored=len(results),
                    future=base["future"],nowcasts=base["nowcasts"]+1,pending=len(combined)-len(results),
                    minimum_periods=sc.MIN_PERIODS,review_candidates=base["review_candidates"],
                    change_weights=False,excluded_historical=base["excluded"]),
                forecasts=forecasts,x5=comparison,
                expectations=dict(asof=ex.OBSERVED,events=len(expectations["events"]),
                    active_consensus_count=sum(r["consensus"] is not None for r in forecasts),
                    surprise_status="blocked_missing_matched_consensus",
                    guidance=[dict(ticker=i["target"]["ticker"],metric=i["target"]["metric"],
                                   status=i["channels"]["management"]["status"],
                                   value=i["channels"]["management"]["value"],unit=i["target"]["unit"],
                                   approximate=i["channels"]["management"]["value"] is not None,
                                   period="FY2026",scope=i["target"]["scope"])
                              for i in states.values() if i["target"]["ticker"] in ("YDEX","X5")]),
                sources=dict(public_ingest=check_sources(refresh),SBER="web_excerpts_only_HTTP403_CI",
                             DOMRF="pinned_web_review",X5_extension="issuer_web_review_no_raw_hash",
                             V2="frozen_public_inputs"),
                event_study=dict(hypotheses=1,id=event["id"],entry=event["entry_date"],exit=event["exit_date"],
                                 registration_status=event["status"],outcome="not_loaded",
                                 ISS_schema="blocked_TLS_run_51928953932",secondary=SECONDARY))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output",type=Path)
    cli.add_argument("--journal",type=Path)
    cli.add_argument("--expected-head")
    cli.add_argument("--refresh-public",action="store_true")
    args = cli.parse_args()
    if args.journal and args.journal.resolve() in args.output.resolve().parents:
        raise ValueError("report outside journal required")
    result = overview(args.journal,args.refresh_public,expected_head=args.expected_head)
    atomic_new(args.output,result)
    print("overview",digest(result),result["scorecard"])


if __name__ == "__main__":
    main()
