"""Metadata-only diagnostic. No database, execution or broker integration."""
import argparse
import hashlib
import io
import json
import os
import re
import stat
import time
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests

from .__main__ import parse_time, benchmark_clock
from .bridge import load_cycle
from .cycle import batch, benchmarks, MoexISSClient, MoexISSError
from .sessions import MSK, windows

REPO = "vkazarin763-cloud/moex-portfolio-system"
REPO_ID = 1477661963
WORKFLOW = "portfolio-research-scheduled.yml"
ROOT = f"https://api.github.com/repos/{REPO}/actions/"
NAME = "current-market-cycle"
LIMIT = 4_000_000
AGE = 21600


class Blocked(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Blocked(reason)


def read(url, token, maximum, deadline):
    """One authenticated API read, optionally one credential-free blob redirect."""
    require(url.startswith(ROOT), "invalid_origin")
    with requests.Session() as session:
        session.trust_env = False
        session.verify = os.getenv("REQUESTS_CA_BUNDLE") or os.getenv("CURL_CA_BUNDLE") or True
        for hop in range(2):
            headers = {"Authorization": "Bearer " + token} if not hop else {}
            remaining = deadline - time.monotonic()
            require(remaining > 0, "timeout")
            with session.get(url, headers=headers, stream=True, timeout=min(8, remaining),
                             proxies=requests.utils.get_environ_proxies(url),
                             allow_redirects=False) as r:
                if r.status_code == 302 and not hop and url.endswith("/zip"):
                    url = r.headers["Location"]
                    u = urlsplit(url)
                    require(u.scheme == "https" and not u.username and not u.password
                            and u.port in (None, 443) and u.hostname and
                            (u.hostname.endswith(".blob.core.windows.net") or
                             u.hostname.endswith(".actions.githubusercontent.com")),
                            "invalid_redirect")
                    session.cookies.clear()
                    continue
                require(r.status_code not in (401, 403), "access_denied")
                require(r.status_code == 200, "http_failure")
                data = bytearray()
                for chunk in r.iter_content(65536):
                    require(time.monotonic() <= deadline, "timeout")
                    require(len(data)+len(chunk) <= maximum, "size_limit")
                    data.extend(chunk)
                return bytes(data)


def unpack(blob, artifact):
    require(0 < len(blob) == artifact["size_in_bytes"] <= LIMIT, "archive_size")
    require("sha256:"+hashlib.sha256(blob).hexdigest() == artifact["digest"], "digest_mismatch")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        files = z.infolist()
        names = [f.orig_filename for f in files]
        require(1 <= len(files) <= 2 and len(set(names)) == len(names)
                and "current_market_cycle.json" in names
                and set(names) <= {"current_market_cycle.json", "current_market_cycle.md"}, "zip_path")
        require(sum(f.file_size for f in files) <= 16_000_000, "zip_limit")
        for f in files:
            require(not f.flag_bits & 1 and f.compress_type in (0, 8) and
                    stat.S_IFMT(f.external_attr >> 16) in (0, stat.S_IFREG), "zip_type")
        require(z.testzip() is None, "zip_crc")
        return z.read("current_market_cycle.json")


def latest(fetch, now, symbols, metadata, cache=None):
    path = f"workflows/{WORKFLOW}/runs?branch=main&status=success&per_page=1"
    runs = json.loads(fetch(path, 500000))["workflow_runs"]
    require(len(runs) == 1, "missing_run")
    run = runs[0]
    for field in ("repository", "head_repository"):
        require(run[field]["id"] == REPO_ID and run[field]["full_name"] == REPO, "wrong_repo")
    require(run["workflow_id"] == 461212510 and run["path"] == ".github/workflows/"+WORKFLOW
            and run["head_branch"] == "main" and run["status"] == "completed"
            and run["conclusion"] == "success" and re.fullmatch("[0-9a-f]{40}",run["head_sha"]),
            "wrong_run")
    rid = run["id"]
    require(type(rid) is int and rid > 0, "run_id")
    result = json.loads(fetch(f"runs/{rid}/artifacts?name={NAME}&per_page=2", 200000))
    require(result["total_count"] == len(result["artifacts"]) == 1, "ambiguous_artifact")
    item = result["artifacts"][0]
    link = item["workflow_run"]
    require(item["name"] == NAME and link["head_branch"] == "main" and
            link["repository_id"] == link["head_repository_id"] == REPO_ID and
            link["id"] == rid and link["head_sha"] == run["head_sha"], "wrong_artifact")
    aid = item["id"]
    require(type(aid) is int and aid > 0 and 0 < item["size_in_bytes"] <= LIMIT
            and re.fullmatch("sha256:[a-f0-9]{64}", item["digest"]), "artifact_metadata")
    start = parse_time(run["run_started_at"])
    created = parse_time(item["created_at"])
    require(start <= created <= parse_time(run["updated_at"]) <= now, "artifact_clock")
    metadata.update(repo=REPO, workflow=WORKFLOW, ref="main", run_id=rid, artifact_id=aid,
                    commit=run["head_sha"], zip_sha256=item["digest"][7:],
                    created_at=created.isoformat(), age_s=int((now-created).total_seconds()))
    require(item["expired"] is False and parse_time(item["expires_at"]) > now, "expired")
    require((now-created).total_seconds() <= AGE, "stale_artifact")
    key = metadata["zip_sha256"]
    if cache is not None and cache.execute("SELECT 1 FROM seen WHERE sha=?", (key,)).fetchone():
        raise Blocked("duplicate_artifact")
    raw = unpack(fetch(f"artifacts/{aid}/zip", LIMIT), item)
    source = load_cycle(raw, symbols, now)
    observed = parse_time(source["observed_at"])
    require(start <= observed <= created, "snapshot_clock")
    metadata.update(json_sha256=source["sha256"], observed_at=observed.isoformat(),
                    status=source["status"])
    if cache is not None:
        cache.execute("INSERT INTO seen VALUES (?)", (key,))
    return source


def observe(symbols, calendar=None, cache=None):
    now = datetime.now(timezone.utc)
    token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
    metadata, source, calls = {}, {}, 0
    deadline = time.monotonic()+24

    def fetch(path, maximum):
        nonlocal calls
        for attempt in range(2):
            require(calls < 4, "request_limit")
            calls += 1
            try:
                return read(ROOT+path, token, maximum, deadline)
            except (requests.Timeout, requests.ConnectionError) as exc:
                if attempt or calls >= 4 or isinstance(exc, requests.exceptions.SSLError):
                    raise
                time.sleep(.25)


    try:
        require(token, "auth_unavailable")
        source = latest(fetch, now, symbols, metadata, cache)
        reason = source["status"]
    except Blocked as e:
        reason = str(e)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, OSError, zlib.error,
            zipfile.BadZipFile, RuntimeError, OverflowError, EOFError):
        reason = "source_unavailable_or_invalid"
    market, quotes, indices, public = "not_requested", {}, {}, 0
    if calendar:
        market = "outside_calendar"
        try:
            cal = json.loads(calendar.read_bytes())
            require(re.fullmatch(r"https://www\.moex\.com/n[0-9]+",cal["source"]), "calendar_source")
            t = datetime.now(timezone.utc)
            window = windows(cal, parse_time).get(t.astimezone(MSK).date().isoformat())
            if window and window[0] <= t < window[1]:
                client = MoexISSClient(timeout=8)
                client.http.trust_env = False
                client.http.max_redirects = 0
                client.http.verify = os.getenv("REQUESTS_CA_BUNDLE") or os.getenv("CURL_CA_BUNDLE") or True
                client.http.proxies.update(requests.utils.get_environ_proxies(client.base_url))
                public += 1
                quotes = batch(client, symbols)
                public += 1
                indices = benchmarks(client)
                market = "observed"
        except (Blocked, KeyError, ValueError, TypeError, OSError, AttributeError, ArithmeticError, MoexISSError):
            market = "market_unavailable" if public else "calendar_invalid"
    end = datetime.now(timezone.utc)
    matrix = {}
    for k in symbols:
        data = source.get("coverage", {}).get(k, {})
        q = quotes.get(k)
        age = (end-parse_time(q["at"])).total_seconds() if q else None
        quote_ok = q and window[0] <= parse_time(q["at"]) <= end < window[1] and 0 <= age <= 180
        blockers = [reason, "missing_independent_assessment", "tariff_and_depth_unconfirmed"]
        if not quote_ok:
            blockers.append("quote_unavailable_or_stale")
        if not data.get("period"):
            blockers.append("report_period_unknown")
        if not data.get("news_covered"):
            blockers.append("news_unknown")
        if data.get("review"):
            blockers.append("issuer_review_required")
        matrix[k] = dict(quote="observed" if quote_ok else "stale_or_missing", quote_age_s=age,
                         report_period=data.get("period"), news_covered=data.get("news_covered"),
                         review=data.get("review"), decision="blocked",
                         reasons=blockers)
    clocks = {}
    if all(row["quote"] == "observed" for row in matrix.values()):
        for k, at in indices.get("observed", {}).items():
            clocks[k] = benchmark_clock({s:{"quote":q} for s,q in quotes.items()}, at, end)
    return dict(mode="report_only", as_of=end.isoformat(), github=metadata, source_status=reason,
                github_reads=calls, market=market, moex_reads=public, readiness=matrix,
                index_clocks=clocks, v2="uncalibrated", short="disabled", fills=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", required=True)
    parser.add_argument("--calendar", type=Path)
    args = parser.parse_args()
    symbols = args.symbols.split(",")
    if not 1 <= len(symbols) <= 50 or len(set(symbols)) != len(symbols) or any(
            not re.fullmatch("[A-Z0-9]{1,12}", k) for k in symbols):
        parser.error("invalid universe")
    print(json.dumps(observe(symbols, args.calendar), indent=2))
