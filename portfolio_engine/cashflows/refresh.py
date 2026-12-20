"""Small public JSON batches for known GIR BO organizations. No PDF or subscription."""
import argparse
from collections import Counter
from datetime import datetime, date, timezone
import json
from pathlib import Path
import time

import requests

from ..data.fns_disclosure_probe import BASE, clean_inn, get
from .rfsd import CODES
from .reconcile import FORMS, load_projection, compare


def extract(forms, issuer, oid, digest, previous, parts, now):
    if not isinstance(forms,list) or not forms:
        raise ValueError("Missing annual reports")
    stamp = now.isoformat()
    result = []
    for form in forms:
        if "INN:"+clean_inn(form["organizationInfo"]["inn"]) != issuer:
            raise ValueError("INN mismatch")
        if not str(form.get("period","")).isdigit():
            continue
        year = int(form["period"])
        if not now.year-2 <= year < now.year:
            continue
        candidates = [i["correction"] for i in form.get("typeCorrections",[])
                      if i["type"] == 12 and (i.get("correction") or {}).get("periodType") == 12]
        if len(candidates) != 1:
            continue
        c = candidates[0]
        if type(c.get("id")) is not int or c["id"] <= 0:
            raise ValueError("Correction ID")
        published = form.get("publishedCorrectionDate")
        if published and not date(year,12,31) < date.fromisoformat(published) <= now.date():
            raise ValueError("Invalid publication date")
        metrics, values, names = {}, {}, {}
        report = dict(forms=names,financial_fields=dict(raw_values=values))
        rf = parts.get(year,{}).get("rows",{}).get(issuer,{})
        for code, name in CODES.items():
            block, okud = FORMS[code[0]]
            table = c.get(block) or {}
            if str(table.get("okud")) != okud:
                continue
            names[block] = okud
            v = table.get("current"+code)
            if type(v) not in (int,float):
                continue
            field = block+".current"+code
            values[field] = v
            okei = str(table.get("okei") or c.get("okei") or "")
            unit = {"383":"RUB","384":"thousand RUB","385":"million RUB"}.get(okei)
            metrics[name] = dict(value=v, method=field, unit=unit, okei=okei or None,
                                 comparison=compare(rf,report,code))
        old = previous.get((issuer,year))
        change = ("new_period" if old is None else "same_revision"
                  if (old["correction_id"],old["published_correction_date"]) == (c["id"],published)
                  else "revision_changed")
        result.append(dict(issuer_key=issuer, basis="RAS_legal_entity", source=f"{BASE}/nbo/organizations/{oid}/bfo/",
                           sha256=digest, correction_id=c["id"], observed_at=stamp, published_at=published,
                           period_start=f"{year}-01-01",period_end=f"{year}-12-31",metrics=metrics,
                           status=change,eligible=False))
    if len({r["period_end"] for r in result}) != len(result):
        raise ValueError("Ambiguous period")
    return result


def batch(previous, parts, start, limit, session, pause=time.sleep):
    if not 1 <= limit <= 20 or start < 0:
        raise ValueError("Invalid batch")
    orgs = {}
    for (key,_), r in previous.items():
        oid = r["organization_id"]
        if type(oid) is not int or oid <= 0 or orgs.setdefault(key,oid) != oid:
            raise ValueError("Organization mapping")
    keys = sorted(orgs)[start:start+limit]
    results, errors = [], {}
    for i, key in enumerate(keys):
        if i:
            pause(1)
        try:
            oid = orgs[key]
            forms,digest = get(session,f"/nbo/organizations/{oid}/bfo/")
            rows = extract(forms,key,oid,digest,previous,parts,datetime.now(timezone.utc))
            if not rows:
                errors[key] = "no_unambiguous_recent_forms"
            results.extend(rows)
        except (ValueError,TypeError,KeyError,AttributeError,RuntimeError,requests.RequestException) as exc:
            errors[key] = str(exc) if type(exc) is RuntimeError else type(exc).__name__
            if isinstance(exc,(RuntimeError,requests.RequestException)):
                break
    return dict(research_only=True,trading_enabled=False,records=results,errors=errors,
                selected=len(keys),organizations=len(orgs),offset=start)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--offset",type=int,default=0)
    parser.add_argument("--limit",type=int,default=3)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    checks = json.loads(Path("docs/portfolio/data/gir_checks.json").read_text())
    parts,digest = load_projection()
    if checks["projection_sha256"] != digest:
        raise ValueError("Projection mismatch")
    previous = {(r["issuer_key"],r["year"]):r for r in checks["records"]}
    with requests.Session() as session:
        session.headers.update({"Accept":"application/json","User-Agent":"MOEX-Portfolio-Research/1.0"})
        data = batch(previous,parts,args.offset,args.limit,session)
    with args.output.open("x") as out:
        json.dump(data,out,allow_nan=False,indent=1)
    rows = data["records"]
    print("CASH refresh",data["organizations"],data["selected"],len(rows),Counter(r["status"] for r in rows),
          "dated",sum(bool(r["published_at"]) for r in rows),
          "cfo",sum("operating_cash_flow" in r["metrics"] for r in rows),
          "units",sum(bool(v["unit"]) for r in rows for v in r["metrics"].values()),
          "errors",Counter(data["errors"].values()))
    if data["errors"] or not rows:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
