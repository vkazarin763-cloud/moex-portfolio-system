"""Pinned archive reconciliation. Only aggregates go to stdout."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from zipfile import ZipFile

from .bridge import load_cycle
from .sessions import digest

PINS = {"17883740438.zip":"f7087d604f09b9e3e5eb7d11cb4e6e906fff7fbf6a8b4cd53f807973d8efc442",
        "17870462392.zip":"1de3be8a92a7b5b1bbca1c9e33df30670515bc7c0098e8192e84c0a451a17a34",
        "17840450102.zip":"e3b8ac7ab85cd6de58b0873793609bdabbea976fe84344c4eaa87a8a6c69d54a"}
REV = "060fef0f4ba48221471cb659de3da1bcd57f5fc6"
BASE = "838cda361e03ac5b95ae09c63f37af52455655a6"


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate identity")
        result[key] = value
    return result


def reference():
    def read(rev, path):
        return subprocess.check_output(["git","show",rev+":portfolio_engine/"+path])
    raw = read(BASE, "data/public_research_checkpoint_2026_12_20.json")
    if sha256(raw.rstrip(b"\n")).hexdigest() != "4e3033d28c8ad06be66028036422803c6e86f8183f12d615abf18411e0dead01":
        raise ValueError("identity checkpoint")
    identity = json.loads(raw)["identity"]
    issuers = unique((k,g["issuer_key"]) for g in identity["issuer_groups"] for k in g["tickers"])
    isin = unique((i["secid"],i["isin"]) for i in identity["instruments"])
    catalog = {}
    for name in ("fresh_primary_catalog_2026_12_25","held_cash_bridge_catalog_2026_12_25",
                 "large_issuer_cash_debt_catalog","held_financial_sector_catalog","priority_corporate_catalog"):
        for r in json.loads(read(REV,"fundamentals/"+name+".json")):
            catalog[(r["ticker"],r["issuer"],r["period"],r["url"],r["raw_sha256"],r["pdf_sha256"])] = r
    return issuers, isin, catalog


def publish(report, directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = directory/(digest(report)+".json")
    if dest.exists():
        if digest(json.loads(dest.read_bytes())) != digest(report):
            raise ValueError("cache conflict")
        return "unchanged"
    tmp = directory/(dest.name+"."+str(os.getpid()))
    with tmp.open("x") as f:
        json.dump(report,f,indent=2)
    tmp.replace(dest)
    return "created"


def audit(root):
    for name, pin in PINS.items():
        if sha256((root/name).read_bytes()).hexdigest() != pin:
            raise ValueError("archive fingerprint")
    issuers, isin, catalog = reference()
    with ZipFile(root/"17883740438.zip") as z, ZipFile(root/"17870462392.zip") as stress:
        def read(name):
            return json.loads(z.read(name+".json"))
        quotes = read("quote-synchronization")
        observed = quotes["source_observed_at"]
        if json.loads(stress.read("portfolio-stress.json"))["source_observed_at"] != observed:
            raise ValueError("stress clock")
        def table(name, key):
            d = read(name)
            if d["paper_observed_at"] != observed or d["research_only"] is not True or d["trading_enabled"] is not False:
                raise ValueError("scope")
            return unique((r[key],r) for r in d["rows"])
        ledger = table("held-evidence-ledger-reviewed","issuer")
        values = table("held-valuation-research","issuer")
        positions = table("held-thesis-audit","ticker")
        marks = unique((r["ticker"],r) for r in quotes["rows"])
    if len(positions) != 41 or positions.keys() != marks.keys():
        raise ValueError("incomplete universe")
    news = load_cycle(root/"17840450102.zip", positions, datetime.now(timezone.utc))
    docs, rows = {}, {}
    for k,p in sorted(positions.items()):
        issuer = p["issuer"]
        l, v, q = ledger[issuer], values[issuer], marks[k]
        if issuers.get(k) != issuer or k not in l["tickers"] or k not in v["tickers"] or not isin.get(k):
            raise ValueError("identity conflict")
        if l["approved"] or l["eligible"] or v["verified_fair_value_rub"] is not None:
            raise ValueError("unexpected promotion")
        refs = []
        for e in l["evidence"]:
            for a in e["source_refs"]:
                h = a["pdf_sha256"]
                if not re.fullmatch("[a-f0-9]{64}",h):
                    raise ValueError("document fingerprint")
                if h not in docs:
                    path = root/(h+".pdf")
                    docs[h] = dict(rechecked=path.exists() and sha256(path.read_bytes()).hexdigest()==h)
                match = catalog.get((k,issuer,a["period"],a["url"],a.get("raw_sha256"),h))
                refs.append(dict(pdf=h,period=a["period"],unit=e["unit"],source=a["url"],
                                 catalog=bool(match),posted=match.get("posted") if match else None,
                                 published_at=None,retrieved_at=None))
        scope = l["current_reporting_scope"]["assessment"] or {}
        coverage = news["coverage"].get(k,{})
        priority = ("recover_primary" if not l["primary_numeric"] else "complete_ttm" if not l["ttm_present"]
                    else "review_basis" if scope.get("basis") != "ifrs_basis_assertion_observed"
                    else "reconcile_and_date")
        rows[k] = dict(issuer=issuer,isin=isin[k],sector_candidate=v["sector_candidate"],
                       period=l["effective_period"],documents=refs,primary=l["primary_numeric"],
                       ttm=l["ttm_present"],basis=scope.get("basis"),review=scope.get("review"),
                       archived_quality=q["model_mark_quality"],strict_at_capture=q["strict_quote_at_cycle"],
                       quote_at=q["model_mark_at"],news=coverage,priority=priority,
                       normalized_verified=False,freshness="unverified",assessment=None,regime=None,
                       commission=None,borrow="unknown" if p["direction"]=="SHORT" else "not_applicable",
                       decision="blocked")
    queue = sorted(rows,key=lambda k:(["recover_primary","complete_ttm","review_basis","reconcile_and_date"].index(rows[k]["priority"]),k))
    return dict(schema="archive-audit/1",pins=PINS,observed=observed,news_end=news["news_end"],
                news_status=news["status"],documents=docs,rows=rows,queue=queue)


def summary(report):
    rows = list(report["rows"].values())
    refs = [a for r in rows for a in r["documents"]]
    return dict(positions=len(rows),unique_isin=len({r["isin"] for r in rows}),
                sectors=len({r["sector_candidate"] for r in rows}),refs=len(refs),
                unique_pdf=len(report["documents"]),rechecked=sum(d["rechecked"] for d in report["documents"].values()),
                pinned=len({a["pdf"] for a in refs if a["catalog"]}),
                posted=len({a["pdf"] for a in refs if a["posted"]}),
                news_covered=sum(bool(r["news"].get("news_covered")) for r in rows),
                news_review=sum(bool(r["news"].get("review")) for r in rows),
                **{key:Counter(str(r[key]) for r in rows) for key in
                   ("archived_quality","priority","borrow","decision","primary","ttm","strict_at_capture")})


def cached(root, directory):
    inputs = {name:sha256((root/name).read_bytes()).hexdigest() for name in PINS}
    if inputs != PINS:
        raise ValueError("archive fingerprint")
    # The manifest covers optional local confirmations as well as the source code.
    pdf = {p.name:sha256(p.read_bytes()).hexdigest() for p in root.glob("*.pdf")
           if re.fullmatch("[a-f0-9]{64}.pdf",p.name)}
    code = [sha256(Path(__file__).with_name(n).read_bytes()).hexdigest()
            for n in ("audit.py","bridge.py")]
    key = digest([inputs, pdf, code, BASE, REV])
    index = directory/(key+".index")
    if index.exists():
        h = index.read_text()
        if not re.fullmatch("[a-f0-9]{64}",h):
            raise ValueError("cache index")
        report = json.loads((directory/(h+".json")).read_bytes())
        if digest(report) != h:
            raise ValueError("cache conflict")
        return report, "unchanged"
    report = audit(root)
    status = publish(report,directory)
    tmp = directory/(key+"."+str(os.getpid()))
    with tmp.open("x") as stream:
        stream.write(digest(report))
    tmp.replace(index)
    return report, status


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("private",type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    result, status = cached(args.root,args.private)
    print(json.dumps(dict(summary(result),cache=status)))
