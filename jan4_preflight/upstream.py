"""Local GitHub REST exports and original ZIP, never a provider client."""
import hashlib
import io
import json
import os
import stat
import time
import zipfile
from datetime import date, datetime
from pathlib import Path

from jan4 import ENGINE, PRODUCER, latest, require, session, unique


def stamp(s):
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    require(d.utcoffset() is not None and d.timestamp().is_integer(), "clock")
    return int(d.timestamp())


def check(bundle, archive, now):
    # Authenticated exporter must attest both actual checkout pins separately.
    runs = bundle["runs"]
    artifacts = bundle["artifacts"]
    require(runs["total_count"] == len(runs["workflow_runs"]) > 0 and
            artifacts["total_count"] == len(artifacts["artifacts"]), "pagination")
    rows = []
    for r in runs["workflow_runs"]:
        rows.append(dict(r, repository=r["repository"]["full_name"],
                         head_repository=r["head_repository"]["full_name"],
                         created_at=stamp(r["created_at"]), updated_at=stamp(r["updated_at"]),
                         producer_pin=bundle["producer_pin"], artifacts=[]))
    newest = max(rows,key=lambda x:x["run_number"])
    require(bundle["run_id"] == newest["id"], "wrong_run")
    for a in artifacts["artifacts"]:
        newest["artifacts"].append(dict(a,run_id=a["workflow_run"]["id"],
                                        created_at=stamp(a["created_at"])))
    require(len(archive) <= 8*1024**2, "size")
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        require(sorted(z.namelist()) == ["current_market_cycle.json","current_market_cycle.md"], "layout")
        for f in z.infolist():
            require(f.file_size <= 16*1024**2 and not stat.S_ISLNK(f.external_attr >> 16), "member")
        p = json.loads(z.read("current_market_cycle.json"),object_pairs_hook=unique,
                       parse_constant=lambda _: require(False,"number"))
    observed = datetime.fromisoformat(p["observed_at"].replace("Z","+00:00"))
    require(observed.utcoffset() is not None and observed.timestamp() <= now, "clock")
    # REST timestamps have second precision. Do not round away age for freshness.
    at = int(observed.timestamp())
    require(0 <= now-observed.timestamp() <= 21600, "age")
    latest(dict(complete=True,runs=rows,engine_pin=bundle["engine_pin"],
                payload_complete=p["status"]=="complete_within_limited_source_scope",
                source_at=at,download_sha256=hashlib.sha256(archive).hexdigest()),now)
    require(p["research_only"] is True and p["trading_enabled"] is False and
            p["financial_baseline_updated"] is False, "scope")
    hashes = p["source_sha256"]
    require(set(hashes)=={"market_packet","identity","baseline","versioned_checkpoint"}
            and hashes == bundle["source_pins"] and
            all(len(h)==64 and all(c in "0123456789abcdef" for c in h) for h in hashes.values()),"pins")
    s = p["sources"]
    require(set(s)=={"listing","macro","news","disclosures","primary_cashflow"} and
            all(v["status"]=="complete" for v in s.values()),"partial")
    for k in ("listing","macro"):
        t = datetime.fromisoformat(s[k]["observed_at"].replace("Z","+00:00"))
        require(t <= observed and 0 <= now-t.timestamp() <= 21600,"stale")
    n = s["news"]
    start,end = [datetime.fromisoformat(n[k].replace("Z","+00:00")) for k in ("start","end")]
    require(start < end <= observed and 0 <= now-end.timestamp() <= 21600 and
            start.timestamp() <= bundle["required_start"] < end.timestamp(),"news")
    keys = set()
    for r in p["rows"]:
        require(r["issuer_key"] and r["issuer_key"] not in keys and r["tickers"] and
                r["financial_inputs_changed"] is False and
                (r["financial_period_end"] is None or
                 date.fromisoformat(r["financial_period_end"]) <= observed.date()),"row")
        keys.add(r["issuer_key"])
    require(keys and keys==set(bundle["issuer_keys"]) and
            set(n["coverage"])==set(bundle["news_keys"]) and n["coverage"],"coverage")
    return "RESEARCH_ONLY"


def preflight(now, calendar=None, capture=None):
    try:
        result = session(now, calendar)
        if result == "OPEN":
            result = check(*capture(),now) if capture else "SOURCE_UNKNOWN"
    except Exception:
        result = "SOURCE_BLOCKED"
    return dict(status=result,candidate=False,analysis=False,fills=False,drafts=False)


if __name__=="__main__":
    # No independent calendar/exporter installed on hosted runners.
    out = preflight(int(time.time()))
    print(json.dumps(out))
    if "GITHUB_OUTPUT" in os.environ:
        with Path(os.environ["GITHUB_OUTPUT"]).open("a") as dst:
            print("candidate=false",file=dst)
